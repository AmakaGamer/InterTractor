"""JSON-file persistence for inspections (slot C).

One file ``<root>/<id>.json`` per inspection holding a :class:`StoredInspection` envelope: the contract
``Inspection`` plus API-only data (edit history, slot -> job map). Writes are atomic (tmp + ``os.replace``) and
serialised per inspection id; the locks are in-process, so run a single uvicorn worker.

Slots are ``"<POS>.sidewall"``, ``"<POS>.tread"`` and ``"walkaround"``. ``slot_jobs`` records which writer owns
a slot: the id of the newest job that claimed it, or ``MANUAL_OWNER`` after a manual edit. A job result is
applied only if its job still owns the slot (late-job guard); otherwise the stored value is left untouched.
"""

from __future__ import annotations

import enum
import logging
import os
import re
import secrets
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from rodi.contracts import (
    AnyResult,
    DamageItem,
    Inspection,
    InspectionKind,
    Origin,
    ReviewDecision,
    TreadResult,
    TyreCodeResult,
    TyreInspection,
    TyrePosition,
    Vehicle,
    WalkaroundResult,
    updated,
)

logger = logging.getLogger(__name__)

STORE_FORMAT = 1
MANUAL_OWNER = "manual"
WALKAROUND_SLOT = "walkaround"
# Slot owner of an L1 text result attached via /tyre-codes: "l1:<uuid>", so the newest writer wins.
L1_OWNER_PREFIX = "l1:"
SEEDED_POSITIONS = (TyrePosition.FL, TyrePosition.FR, TyrePosition.RL, TyrePosition.RR)
POSITION_ORDER = (*SEEDED_POSITIONS, TyrePosition.SPARE)  # stable order of Inspection.tyres
# Ids use an alphabet without a/b/d so a random id can never contain "bad" (mock failure trigger, see mocks.py).
_ID_ALPHABET = "0123456789cefghjkmnpqrstvwxyz"
_ID_LENGTH = 12
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")  # no dots: blocks "..", ".", "a.b"
_CREATE_ATTEMPTS = 5
_REPLACE_RETRY_DELAY_S = 0.05  # one retry: Windows may briefly lock the file (antivirus/indexer)

TyrePart = Literal["sidewall", "tread"]
_TyreValue = TyreCodeResult | TreadResult


class StoreError(Exception):
    """Base of store failures."""


class InspectionNotFound(StoreError):
    """Unknown or malformed inspection id."""


class StoreCorrupt(StoreError):
    """The stored file exists but cannot be parsed/validated."""


class StoreWriteFailed(StoreError):
    """The file could not be written."""


class DamageNotFound(StoreError):
    """No such damage in the stored walk-around."""


class HistoryAction(enum.StrEnum):
    JOB_RESULT = "job_result"
    MANUAL_EDIT = "manual_edit"
    REVIEW = "review"


class HistoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: datetime
    slot: str
    action: HistoryAction
    previous: AnyResult | DamageItem


class ConformityRecord(BaseModel):
    """Customer conformity on the intake sheet: ticks, optional names/notes and the signature image.

    Personal data: never logged, never returned by an API route except as metadata (the PNG stays in the store).
    ``sheet_fingerprint`` is the fingerprint of the sheet the customer saw; a later mismatch means stale.
    """

    model_config = ConfigDict(extra="forbid")

    signature_png_b64: str = Field(repr=False)
    signed_at: datetime
    sheet_fingerprint: str
    accepted_pending: bool = False
    customer_name: str | None = Field(default=None, repr=False)
    receptionist_name: str | None = Field(default=None, repr=False)
    observations: str | None = Field(default=None, repr=False)


class StoredInspection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: int = STORE_FORMAT
    inspection: Inspection
    history: list[HistoryEntry] = Field(default_factory=list)
    slot_jobs: dict[str, str] = Field(default_factory=dict)
    conformity: ConformityRecord | None = None  # optional: files written before L5 sheets still load


def tyre_slot(position: TyrePosition, part: TyrePart) -> str:
    return f"{position.value}.{part}"


# ------------------------------------------------------------------------------------------ pure helpers


def _now() -> datetime:
    return datetime.now(UTC)


def claim_slot(stored: StoredInspection, slot: str, job_id: str) -> StoredInspection:
    """Register ``job_id`` as the newest writer of ``slot`` (call when an upload starts)."""
    return stored.model_copy(update={"slot_jobs": {**stored.slot_jobs, slot: job_id}})


def _may_write(stored: StoredInspection, slot: str, job_id: str | None) -> bool:
    if job_id is None:  # manual edit: always wins
        return True
    return stored.slot_jobs.get(slot) == job_id


def _sorted_tyres(tyres: list[TyreInspection]) -> list[TyreInspection]:
    return sorted(tyres, key=lambda t: POSITION_ORDER.index(t.position))


def _commit(
    stored: StoredInspection,
    *,
    slot: str,
    job_id: str | None,
    action: HistoryAction,
    previous: AnyResult | DamageItem | None,
    inspection: Inspection,
) -> StoredInspection:
    history = list(stored.history)
    if previous is not None:
        history.append(HistoryEntry(at=_now(), slot=slot, action=action, previous=previous))
    owner = MANUAL_OWNER if job_id is None else job_id
    return StoredInspection(
        format=stored.format,
        inspection=inspection,
        history=history,
        slot_jobs={**stored.slot_jobs, slot: owner},
        conformity=stored.conformity,
    )


def set_tyre_part(
    stored: StoredInspection,
    position: TyrePosition,
    part: TyrePart,
    value: _TyreValue,
    *,
    job_id: str | None,
    action: HistoryAction,
) -> StoredInspection:
    """Replace a tyre's sidewall/tread. Returns ``stored`` itself (same object) if a late job is ignored."""
    slot = tyre_slot(position, part)
    if not _may_write(stored, slot, job_id):
        logger.info("late job result ignored for slot %s", slot)
        return stored
    insp = stored.inspection
    tyres = list(insp.tyres)
    idx = next((i for i, t in enumerate(tyres) if t.position == position), None)
    current = tyres[idx] if idx is not None else TyreInspection(position=position)
    previous = current.sidewall if part == "sidewall" else current.tread
    new_tyre = updated(current, **{part: value})
    if idx is None:
        tyres.append(new_tyre)
    else:
        tyres[idx] = new_tyre
    return _commit(
        stored,
        slot=slot,
        job_id=job_id,
        action=action,
        previous=previous,
        inspection=updated(insp, tyres=_sorted_tyres(tyres)),
    )


def set_walkaround(
    stored: StoredInspection,
    value: WalkaroundResult,
    *,
    job_id: str | None,
    action: HistoryAction,
) -> StoredInspection:
    """Replace the walk-around result (same late-job rules as :func:`set_tyre_part`)."""
    if not _may_write(stored, WALKAROUND_SLOT, job_id):
        logger.info("late job result ignored for slot %s", WALKAROUND_SLOT)
        return stored
    if action is HistoryAction.MANUAL_EDIT:
        value = updated(value, origin=Origin.MANUAL, meta=updated(value.meta, method="manual"))
    committed = _commit(
        stored,
        slot=WALKAROUND_SLOT,
        job_id=job_id,
        action=action,
        previous=stored.inspection.walkaround,
        inspection=updated(stored.inspection, walkaround=value),
    )
    if (
        action is HistoryAction.JOB_RESULT
    ):  # a new engine result is a new sheet: any earlier signature is void
        return clear_conformity(committed)
    return committed


def review_damage(
    stored: StoredInspection, damage_id: str, review: ReviewDecision, note: str | None
) -> StoredInspection:
    """Set the receptionist's review on one damage; the previous item goes to history."""
    walk = stored.inspection.walkaround
    damages = list(walk.damages) if walk is not None else []
    idx = next((i for i, d in enumerate(damages) if d.damage_id == damage_id), None)
    if walk is None or idx is None:
        raise DamageNotFound(damage_id)
    previous = damages[idx]
    damages[idx] = updated(previous, review=review, review_note=note)
    history = [
        *stored.history,
        HistoryEntry(at=_now(), slot=WALKAROUND_SLOT, action=HistoryAction.REVIEW, previous=previous),
    ]
    return StoredInspection(
        format=stored.format,
        inspection=updated(stored.inspection, walkaround=updated(walk, damages=damages)),
        history=history,
        slot_jobs=dict(stored.slot_jobs),
        conformity=stored.conformity,
    )


def set_conformity(stored: StoredInspection, record: ConformityRecord) -> StoredInspection:
    """Store (or replace) the conformity record. No history entry: history holds results and damages only."""
    return stored.model_copy(update={"conformity": record})


def clear_conformity(stored: StoredInspection) -> StoredInspection:
    """Remove the conformity record; returns ``stored`` itself (nothing written) if there is none."""
    if stored.conformity is None:
        return stored
    return stored.model_copy(update={"conformity": None})


# ------------------------------------------------------------------------------------------------ store


def _random_id() -> str:
    return "".join(secrets.choice(_ID_ALPHABET) for _ in range(_ID_LENGTH))


class InspectionStore:
    """File-backed store; ``root`` is created lazily on the first write."""

    def __init__(self, root: Path, id_factory: Callable[[], str] = _random_id) -> None:
        self._root = Path(root)
        self._id_factory = id_factory
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock_for(self, inspection_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(inspection_id, threading.Lock())

    def _lock_existing(self, inspection_id: str) -> threading.Lock:
        """Lock for an id whose file exists; unknown ids raise before any lock entry is created."""
        if not self._path(inspection_id).exists():
            raise InspectionNotFound(inspection_id)
        return self._lock_for(inspection_id)

    def _path(self, inspection_id: str) -> Path:
        if not _ID_RE.fullmatch(inspection_id):
            raise InspectionNotFound("invalid inspection id")
        return self._root / f"{inspection_id}.json"

    def _read(self, inspection_id: str) -> StoredInspection:
        path = self._path(inspection_id)
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise InspectionNotFound(inspection_id) from None
        except (OSError, UnicodeDecodeError) as exc:
            logger.error("store read failed for %s: %s", inspection_id, type(exc).__name__)
            raise StoreCorrupt(inspection_id) from exc
        try:
            return StoredInspection.model_validate_json(raw)
        except ValidationError as exc:
            logger.error("corrupt inspection file %s", inspection_id)
            raise StoreCorrupt(inspection_id) from exc

    def _write(self, inspection_id: str, stored: StoredInspection) -> None:
        path = self._path(inspection_id)
        tmp: Path | None = None
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=self._root, prefix=f"{inspection_id}.", suffix=".tmp")
            tmp = Path(tmp_name)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(stored.model_dump_json(indent=2))
                handle.flush()
                os.fsync(handle.fileno())
            try:
                tmp.replace(path)
            except OSError:
                time.sleep(_REPLACE_RETRY_DELAY_S)
                tmp.replace(path)
        except OSError as exc:
            logger.error("store write failed for %s: %s", inspection_id, type(exc).__name__)
            if tmp is not None:
                tmp.unlink(missing_ok=True)
            raise StoreWriteFailed(inspection_id) from exc

    def create(
        self,
        vehicle: Vehicle | None = None,
        kind: InspectionKind = InspectionKind.CHECK_IN,
        notes: str | None = None,
    ) -> Inspection:
        for _ in range(_CREATE_ATTEMPTS):
            inspection_id = self._id_factory()
            with self._lock_for(inspection_id):
                if self._path(inspection_id).exists():
                    continue
                inspection = Inspection(
                    inspection_id=inspection_id,
                    kind=kind,
                    created_at=_now(),
                    vehicle=vehicle or Vehicle(),
                    tyres=[TyreInspection(position=p) for p in SEEDED_POSITIONS],
                    notes=notes,
                )
                self._write(inspection_id, StoredInspection(inspection=inspection))
                return inspection
        raise StoreWriteFailed("could not allocate a unique inspection id")

    def get(self, inspection_id: str) -> StoredInspection:
        with self._lock_existing(inspection_id):
            return self._read(inspection_id)

    def update(
        self, inspection_id: str, fn: Callable[[StoredInspection], StoredInspection]
    ) -> StoredInspection:
        """Atomic read-modify-write. If ``fn`` raises or returns its input unchanged, nothing is written."""
        with self._lock_existing(inspection_id):
            current = self._read(inspection_id)
            new = fn(current)
            if new is not current:
                self._write(inspection_id, new)
            return new
