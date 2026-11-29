"""Level 2 orchestrator: sidewall photo(s) of ONE tyre -> ``TyreCodeResult`` (matches ``SidewallReader``).

Per image: ``prepare_image`` (gate + quality) -> model read 1 on the overview+tiles views -> read 2 on the
CLAHE-enhanced views (on doubt, or to corroborate a value; ``ok`` itself is a calibrated threshold, D-030) ->
read 3 on the sharpened views only if reads 1 and 2 both parse and conflict. Every read of one image sends different
bytes, and a request identical to an earlier one is never sent again (it would only hit the cache and fake a vote).
Hard cap ``MAX_READS`` model calls per image. Images are then merged into one tyre by ``rodi.tyre.validate``.
That sequence is the ``baseline`` ``ReadStrategy``; the others (``STRATEGIES``) exist so the L2 eval can compare
them on our photos (``eval/l1l2_eval.py --variant``); production uses ``Settings.l2_read_strategy``.

Never raises: every failure becomes a typed ``error``/``unmeasurable`` result with a reason and flags.
"""

from __future__ import annotations

import functools
import hashlib
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from rodi.config import get_settings
from rodi.contracts import Flag, FlagCode, Meta, Status, TyreCodeResult, TyrePosition
from rodi.errors import ExternalServiceError, InputQualityError, RodiError
from rodi.llm import (
    ImageInput,
    LLMOutputInvalidError,
    ProviderRefusalError,
    VisionLLM,
    describe_error,
    get_llm_client,
)
from rodi.tyre.imageprep import PreparedImage, ViewSet, build_views, prepare_image
from rodi.tyre.validate import (
    MAX_READS,
    METHOD,
    ImageDecoding,
    apply_image_quality,
    build_result,
    combine_reads,
    decode_read,
    dedupe_flags,
    merge_images,
    needs_reread,
    prefer_upright,
    quality_problems,
)
from rodi.tyre.vlm_schema import PROMPT_VERSION, SidewallRead, load_prompt

logger = logging.getLogger(__name__)

MAX_REASON_CHARS = 200  # provider messages are cut to this before they reach a result
UPRIGHT_MIN_DEG = (
    20  # guess: below this slant the model reads the text as is (curved text is never exactly level)
)


@dataclass(frozen=True)
class ReadStrategy:
    """Which model reads one image gets. A strategy without ``reread`` can never reach ``ok`` (one read only)."""

    first: ViewSet = ViewSet.OVERVIEW_TILES
    reread: bool = True  # 2nd read on CLAHE views on doubt or to corroborate a parsed value
    always_reread: bool = False  # 2nd read even when the first found nothing and had no doubt
    tiebreak: bool = True  # 3rd read on sharpened views when reads 1 and 2 parse and conflict
    upright: bool = False  # 2nd read on the photo turned by the first read's text_rotation_deg (D-028)


# Variants compared in plan A-l2-sidewall step 6 (keep the names in sync with Settings.l2_read_strategy).
STRATEGIES: dict[str, ReadStrategy] = {
    "baseline": ReadStrategy(),
    "overview": ReadStrategy(first=ViewSet.OVERVIEW, reread=False, tiebreak=False),
    "overview_tiles": ReadStrategy(reread=False, tiebreak=False),
    "overview_tiles_upright": ReadStrategy(reread=False, tiebreak=False, upright=True),
    "no_tiebreak": ReadStrategy(tiebreak=False),
    "verify_always": ReadStrategy(always_reread=True),
}


@dataclass
class _ImageOutcome:
    """What happened to one input file."""

    name: str
    prepared: PreparedImage | None = None
    decoding: ImageDecoding | None = None
    calls: int = 0
    flags: list[Flag] = field(default_factory=list)  # file-level problems (corrupt, unusable, model failure)
    reasons: list[str] = field(default_factory=list)
    service_failed: bool = False  # transport/provider error (not just an invalid answer)
    model_failed: bool = False  # any call of this image ended in LLM_FAILED/LLM_REFUSED
    models: list[str] = field(default_factory=list)  # model id that answered each successful call
    text_rotation_deg: int | None = None  # the first read's estimate of the turn that makes the text upright


def _short(exc: BaseException) -> str:
    """Reason text for an exception: our own (already sanitised) errors keep their message, others only class."""
    if isinstance(exc, RodiError):
        return f"{type(exc).__name__}: {str(exc)[:MAX_REASON_CHARS]}"
    return describe_error("model", exc)


def _conflict(a: ImageDecoding, b: ImageDecoding) -> bool:
    """Both reads parsed size (or DOT) to different values. Markings differences never count (optional extra)."""
    pairs = ((a.size, b.size), (a.dot, b.dot))
    return any(x.parsed and y.parsed and x.key != y.key for x, y in pairs)


def _request_hash(prompt: str, views: Sequence[ImageInput]) -> str:
    h = hashlib.sha256(prompt.encode("utf-8"))
    for view in views:
        h.update(len(view.data).to_bytes(8, "big"))
        h.update(view.data)
    return h.hexdigest()


def _call(
    client: VisionLLM,
    prompt: str,
    views: Sequence[ImageInput],
    out: _ImageOutcome,
    reference_date: date | None,
    seen: set[str],
) -> ImageDecoding | None:
    """One model call; failures are recorded on ``out`` and yield ``None``.

    A request already sent for this tyre (same prompt and view bytes) is not repeated nor counted: a cached
    answer would vote twice for the same evidence.
    """
    digest = _request_hash(prompt, views)
    if digest in seen:
        logger.info("skipping duplicate model request for %s", out.name)
        return None
    seen.add(digest)
    out.calls += 1
    try:
        read = client.generate_structured(
            prompt=prompt, images=views, schema=SidewallRead, prompt_version=PROMPT_VERSION
        )
    except ProviderRefusalError as exc:
        out.flags.append(Flag(code=FlagCode.LLM_REFUSED, message=f"{out.name}: model declined to answer"))
        out.reasons.append(f"{out.name}: model refused ({_short(exc)})")
        out.model_failed = out.service_failed = True
        return None
    except (ValidationError, LLMOutputInvalidError):
        out.flags.append(Flag(code=FlagCode.LLM_FAILED, message=f"{out.name}: model output invalid"))
        out.reasons.append(f"{out.name}: model output invalid")
        out.model_failed = True
        return None
    except ExternalServiceError as exc:
        out.flags.append(Flag(code=FlagCode.LLM_FAILED, message=f"{out.name}: model call failed"))
        out.reasons.append(f"{out.name}: model call failed ({_short(exc)})")
        out.model_failed = out.service_failed = True
        return None
    out.models.append(
        client.model_id
    )  # after the call: with provider fallback the answering model may change
    if len(out.models) == 1:
        out.text_rotation_deg = read.text_rotation_deg
    return decode_read(read, reference_date=reference_date)


def _needs_upright(turn: int | None) -> bool:
    """The first read says the text is turned by at least ``UPRIGHT_MIN_DEG`` (either way, any angle)."""
    return turn is not None and abs(((turn + 180) % 360) - 180) >= UPRIGHT_MIN_DEG


def _wants_second_read(first: ImageDecoding) -> bool:
    """Doubt (on_doubt policy) or a value that still needs a corroborating read before it can be ``ok``."""
    return needs_reread(first) or first.size.parsed or first.dot.parsed


def _read_image(
    client: VisionLLM,
    prompt: str,
    prepared: PreparedImage,
    out: _ImageOutcome,
    reference_date: date | None,
    seen: set[str],
    strategy: ReadStrategy,
) -> None:
    """Up to ``MAX_READS`` calls for one usable image; sets ``out.decoding`` when at least one read parsed."""
    reads: list[ImageDecoding] = []

    def take(view_set: ViewSet) -> ImageDecoding | None:
        decoded = _call(client, prompt, build_views(prepared, view_set), out, reference_date, seen)
        if decoded is not None:
            reads.append(decoded)
        return decoded

    first = take(strategy.first)
    turn = out.text_rotation_deg
    if strategy.upright and first is not None and not out.service_failed and _needs_upright(turn):
        views = build_views(prepared, strategy.first, rotation_deg=float(turn or 0))
        upright = _call(client, prompt, views, out, reference_date, seen)
        out.decoding = prefer_upright(first, upright) if upright is not None else first
        return
    wants = first is None or strategy.always_reread or _wants_second_read(first)
    if strategy.reread and not out.service_failed and wants:
        second = take(ViewSet.ENHANCED)
        if (
            strategy.tiebreak
            and not out.service_failed
            and first is not None
            and second is not None
            and out.calls < MAX_READS
            and _conflict(first, second)
        ):
            take(ViewSet.SHARPENED)  # tie-breaker on a third, different view of the same photo
    out.decoding = combine_reads(reads) if reads else None


def _prepare(path: Path) -> _ImageOutcome:
    out = _ImageOutcome(name=path.name)
    try:
        prepared = prepare_image(path)
    except InputQualityError as exc:
        # PARTIAL_VIEW is informative and non-blocking: if the other photos cover size and DOT the result can
        # still be ok; if they do not, FIELD_MISSING (blocking) is raised by the validation anyway.
        out.flags.append(Flag(code=FlagCode.PARTIAL_VIEW, message=f"unusable file {path.name}: {exc}"[:300]))
        out.reasons.append(f"{path.name}: unreadable image file")
        return out
    out.prepared = prepared
    out.flags.extend(prepared.quality.flags)
    if prepared.quality.unusable_reason:
        out.reasons.append(f"{path.name}: {prepared.quality.unusable_reason}")
    return out


def _usable(out: _ImageOutcome) -> bool:
    return out.prepared is not None and out.prepared.quality.unusable_reason is None


def _meta(
    outcomes: Sequence[_ImageOutcome],
    started: float,
    reference_date: date | None,
    primary_model: str | None = None,
    strategy_name: str | None = None,
) -> Meta:
    """``model`` is the last model that answered a read of THIS tyre (None if none did)."""
    extra: dict[str, str | int | float | bool | None] = {"llm_calls": sum(o.calls for o in outcomes)}
    if strategy_name is not None:
        extra["read_strategy"] = strategy_name
    answered = [m for o in outcomes for m in o.models]
    models = sorted(set(answered))
    if primary_model is not None and any(m != primary_model for m in answered):
        extra["fallback_used"] = True  # path record: some read came from the fallback provider
    if len(models) > 1:
        extra["models"] = ",".join(models)  # provider fallback switched model during this tyre
    if reference_date is not None:
        extra["reference_date"] = reference_date.isoformat()
    return Meta(
        method=METHOD,
        model=answered[-1] if answered else None,
        prompt_version=PROMPT_VERSION,
        input_sha256=[o.prepared.sha256 for o in outcomes if o.prepared is not None],
        elapsed_s=round(time.monotonic() - started, 3),
        extra=extra,
    )


def _failed(
    status: Status, reason: str, flags: Sequence[Flag], meta: Meta, element_id: str,
    position: TyrePosition | None, names: Sequence[str],
) -> TyreCodeResult:  # fmt: skip
    base = TyreCodeResult.failed(
        level=2, element_id=element_id, status=status, reason=reason, method=METHOD, flags=flags
    )
    return base.model_copy(update={"meta": meta, "position": position, "source_files": list(names)})


def _with_quality(out: _ImageOutcome, decoding: ImageDecoding) -> ImageDecoding:
    """The image's decoding with its measured quality problems (blur, glare, exposure, resolution) priced in."""
    problems = quality_problems(out.prepared.quality.flags) if out.prepared is not None else frozenset()
    return apply_image_quality(decoding, problems)


def _assemble(
    outcomes: Sequence[_ImageOutcome], *, element_id: str, position: TyrePosition | None, meta: Meta
) -> TyreCodeResult:
    names = [o.name for o in outcomes]
    file_flags = dedupe_flags([f for o in outcomes for f in o.flags])
    reasons = "; ".join(r for o in outcomes for r in o.reasons) or "no usable image"
    decoded = [(o.name, _with_quality(o, o.decoding)) for o in outcomes if o.decoding is not None]
    if not decoded:
        status = Status.ERROR if any(o.service_failed for o in outcomes) else Status.UNMEASURABLE
        return _failed(status, reasons, file_flags, meta, element_id, position, names)
    result = build_result(
        merge_images(decoded), element_id=element_id, position=position, source_files=names, meta=meta
    )
    existing = {(f.code, f.field, f.message) for f in result.flags}
    added = [f for f in file_flags if (f.code, f.field, f.message) not in existing]
    update: dict[str, object] = {"flags": [*result.flags, *added]}
    if any(o.model_failed for o in outcomes) and result.status is Status.OK:
        update.update(
            status=Status.LOW_CONFIDENCE,
            needs_verification=True,
            reason="needs verification: model call failed for an image",
        )
    return result.model_copy(update=update)


def _read_all(
    outcomes: Sequence[_ImageOutcome], llm: VisionLLM, reference_date: date | None, strategy: ReadStrategy
) -> None:
    prompt = load_prompt()
    seen: set[str] = set()  # request hashes of this tyre: no read may repeat another's evidence
    for o in outcomes:
        if o.prepared is not None and _usable(o):
            _read_image(llm, prompt, o.prepared, o, reference_date, seen, strategy)


@functools.lru_cache(maxsize=1)
def default_client() -> VisionLLM:
    """One process-wide client, so the fallback circuit breaker and cache state persist across tyres.

    Failures are not cached (``lru_cache`` does not store exceptions): a missing key is retried on the next tyre.
    Tests call ``default_client.cache_clear()``. ``RODI_L2_MODEL`` (when set) replaces ``vlm_model`` for L2 only.
    """
    settings = get_settings()
    if settings.l2_model:
        return get_llm_client(settings.model_copy(update={"vlm_model": settings.l2_model}))
    return get_llm_client()


def _no_client(
    exc: Exception, outcomes: Sequence[_ImageOutcome], started: float, reference_date: date | None,
    element_id: str, position: TyrePosition | None, names: Sequence[str],
) -> TyreCodeResult:  # fmt: skip
    logger.warning("vision client unavailable: %s", _short(exc))
    flag = Flag(code=FlagCode.LLM_FAILED, message="vision model not available")
    return _failed(
        Status.ERROR, f"vision model not available ({_short(exc)})", [flag],
        _meta(outcomes, started, reference_date), element_id, position, names,
    )  # fmt: skip


def read_sidewall(
    images: Sequence[Path],
    *,
    element_id: str,
    position: TyrePosition | None = None,
    client: VisionLLM | None = None,
    reference_date: date | None = None,
    strategy: str | None = None,
) -> TyreCodeResult:
    """Read the sidewall photo(s) of one tyre. ``client`` defaults to ``get_llm_client()`` (resolved lazily).

    ``strategy`` names an entry of ``STRATEGIES`` (default ``Settings.l2_read_strategy``); unknown -> error result.
    """
    started = time.monotonic()
    names = [Path(p).name for p in images]
    try:
        name = strategy or get_settings().l2_read_strategy
        if name not in STRATEGIES:
            return _failed(
                Status.ERROR, f"unknown read strategy {name!r}", [], _meta([], started, reference_date),
                element_id, position, names,
            )  # fmt: skip
        outcomes = [_prepare(Path(p)) for p in images]
        if not outcomes:
            meta = _meta([], started, reference_date)
            return _failed(Status.UNMEASURABLE, "no image given", [], meta, element_id, position, [])
        primary_model: str | None = None
        if any(_usable(o) for o in outcomes):
            try:
                llm = client if client is not None else default_client()
            except Exception as exc:
                return _no_client(exc, outcomes, started, reference_date, element_id, position, names)
            _read_all(outcomes, llm, reference_date, STRATEGIES[name])
            primary_model = getattr(llm, "primary_model_id", None)  # only fallback clients expose it
        meta = _meta(outcomes, started, reference_date, primary_model, name)
        return _assemble(outcomes, element_id=element_id, position=position, meta=meta)
    except Exception as exc:
        logger.exception("read_sidewall failed for %s", element_id)
        return TyreCodeResult.failed(
            level=2,
            element_id=element_id,
            status=Status.ERROR,
            reason=f"internal error: {type(exc).__name__}",
            method=METHOD,
        ).model_copy(update={"source_files": names, "position": position})
