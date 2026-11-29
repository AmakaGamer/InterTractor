"""Safe resolution of artefact refs (evidence frames/crops) to JPEG files under the artefacts root.

An artefact ref is untrusted text (it reaches us in a URL and in stored JSON). ``resolve_artifact`` returns a
path only when every check passes and ``None`` otherwise, so callers cannot tell *why* (no existence oracle).
Never logs the ref or the path.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Final

from pydantic import TypeAdapter, ValidationError

from rodi.contracts import ArtifactRef, WalkaroundResult

logger = logging.getLogger(__name__)

ImageSource = Callable[[str], bytes | None]

ARTIFACT_PREFIX: Final = "l5/"  # evidence written by rodi/damage lives under <root>/l5/
ALLOWED_SUFFIXES: Final = frozenset({".jpg", ".jpeg"})
MAX_ARTIFACT_BYTES: Final = 10 * 1024 * 1024  # guess: a 1080p JPEG is < 1 MB; 10 MB bounds memory per request
_JPEG_MAGIC: Final = b"\xff\xd8\xff"
_REF_ADAPTER: Final = TypeAdapter(ArtifactRef)


def allowed_refs(walkaround: WalkaroundResult) -> frozenset[str]:
    """Every ref this walkaround references (hero, evidence frames, crops): the per-inspection allowlist."""
    refs: set[str] = set()
    evidences = [e for d in walkaround.damages for e in d.evidence]
    if walkaround.hero_frame is not None:
        evidences.append(walkaround.hero_frame)
    for ev in evidences:
        refs.add(ev.frame_ref)
        if ev.crop_ref is not None:
            refs.add(ev.crop_ref)
    return frozenset(refs)


def _ref_is_safe(ref: str) -> bool:
    if not ref.startswith(ARTIFACT_PREFIX) or "\\" in ref or "%" in ref:
        return False
    try:
        _REF_ADAPTER.validate_python(ref)
    except ValidationError:
        return False
    return Path(ref).suffix.lower() in ALLOWED_SUFFIXES


def _is_jpeg_file(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size > MAX_ARTIFACT_BYTES:
            return False
        with path.open("rb") as handle:
            return handle.read(len(_JPEG_MAGIC)) == _JPEG_MAGIC
    except OSError:
        return False


def resolve_artifact(root: Path, ref: str, allowed: Iterable[str]) -> Path | None:
    """Real path of ``ref`` under ``root`` if it is allowed, well-formed, inside root and a JPEG; else None."""
    if ref not in frozenset(allowed) or not _ref_is_safe(ref):
        return None
    try:
        root_real = root.resolve(strict=True)
        candidate = (root_real / ref).resolve(strict=True)  # follows symlinks, then re-checked below
    except (OSError, RuntimeError):
        return None
    if not candidate.is_relative_to(root_real) or not _is_jpeg_file(candidate):
        return None
    return candidate


def make_image_source(root: Path, allowed: Iterable[str]) -> ImageSource:
    """``ImageSource`` reading allowed JPEGs under ``root``; None for anything unresolvable or unreadable."""
    allowed_set = frozenset(allowed)

    def _read(ref: str) -> bytes | None:
        path = resolve_artifact(root, ref, allowed_set)
        if path is None:
            return None
        try:
            return path.read_bytes()
        except OSError:
            logger.warning("artifact unreadable after resolve")
            return None

    return _read
