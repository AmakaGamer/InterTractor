"""L5 orchestrator: one walk-around video -> ``WalkaroundResult`` (matches ``WalkaroundAnalyser``).

Pipeline (plan A-l5-engine, section 1):
gate + frame selection -> survey call (16 thumbnails, non-fatal) -> detect calls (batches of consecutive frames with a
one-frame overlap, thread pool) -> orientation (car side from geometry) -> candidates -> clusters -> verify calls
(best ``MAX_VERIFY_CALLS`` clusters by provisional score) -> final score/status -> evidence files -> result.

Honesty rules: an unusable video is ``unmeasurable`` and no model is called; no client or no successful detect call is
``error`` + ``llm_failed``; failed calls make the result ``low_confidence`` and zones nobody saw stay ``unseen``;
free text from the model never reaches the output. Never raises: any unexpected exception becomes an ``error``.

Optional condition check (``Settings.l5_condition_check``): one comparative call on <= 8 already-selected frames
judging headlights, mirrors and wheels. Its findings are ordinary candidates tagged ``CandidateSource.CONDITION``: they
never count as corroboration, are never sent to verify and are never confirmed (one opinion, not evidence).

Hard call cap per video: ``MAX_CALLS_PER_VIDEO`` (enforced by ``_Budget``, not only by construction).
"""

from __future__ import annotations

import functools
import hashlib
import logging
import statistics
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Generic, TypeVar

import cv2
from pydantic import BaseModel, ValidationError

from rodi.config import get_settings
from rodi.contracts import (
    BBox,
    CarPart,
    DamageStatus,
    Evidence,
    Flag,
    FlagCode,
    InspectionKind,
    Meta,
    Severity,
    Side,
    Status,
    VideoInfo,
    WalkaroundResult,
    updated,
)
from rodi.damage.aggregate import (
    DEFAULT_SAMPLE_INTERVAL_S,
    DROP_BELOW,
    MAX_EVIDENCE,
    SHARP_MIN_REL,
    SIDE_CONFLICT_CONF,
    SYMMETRIC_PARTS,
    W_VERIFY,
    Candidate,
    CandidateSource,
    Cluster,
    Verification,
    Visibility,
    best_candidates,
    build_items,
    clean_and_unseen_zones,
    cluster,
    score,
)
from rodi.damage.evidence import (
    ArtifactWriter,
    build_evidence,
    choose_hero,
    draw_box_view,
    encode_jpeg,
    make_crop,
    upscale_for_verify,
)
from rodi.damage.frames import FrameSelection, SelectedFrame, decode_jpeg, select_frames
from rodi.damage.orientation import SIDE_CONF_MIN, ResolvedView, resolve_damage_side, resolve_views
from rodi.damage.refine import REFINE_PROMPT_VERSION, Refined, RefineOutcome, RefineRead, refine_location
from rodi.damage.vlm_schema import (
    CONDITION_DEFECT,
    CONDITION_PROMPT_VERSION,
    DETECT_PROMPT_DEFAULT,
    DETECT_PROMPTS,
    MAX_CONDITION_IMAGES,
    MAX_DETECT_FRAMES,
    MAX_SURVEY_FRAMES,
    SURVEY_PROMPT_VERSION,
    VERIFY_PROMPT_VERSION,
    Condition,
    ConditionImage,
    ConditionPart,
    ConditionRead,
    ConditionVerdict,
    DamageDetail,
    DamageRead,
    DetectBatchRead,
    FrameLabel,
    FrameProblem,
    FrameRead,
    LookalikeRisk,
    PaintColour,
    SurveyRead,
    Verdict,
    VerifyRead,
    ViewKind,
    bbox_in_frame,
    build_condition_prompt,
    build_detect_prompt,
    build_survey_prompt,
    build_verify_prompt,
)
from rodi.damage.zones import CANONICAL_ZONES
from rodi.errors import ExternalServiceError, InputQualityError, RodiError
from rodi.llm import (
    ImageInput,
    LLMOutputInvalidError,
    ProviderRefusalError,
    VisionLLM,
    describe_error,
    get_llm_client,
)

logger = logging.getLogger(__name__)

METHOD = "vlm_frames_v1"
DETECT_BATCH_FRAMES = 6  # plan s.1: consecutive frames per detect call (sweep 4/6/8 in the eval)
DETECT_OVERLAP_FRAMES = 1  # plan s.1: a damage on a batch boundary is seen by two calls
MAX_DETECT_CALLS = 16  # plan s.1 call budget
MAX_VERIFY_CALLS = 10  # plan s.1 call budget
SURVEY_CALLS = 1
CONDITION_CALLS = 1  # plan E3b: one comparative lamps/mirrors/wheels call, only with l5_condition_check
MAX_CALLS_PER_VIDEO = SURVEY_CALLS + MAX_DETECT_CALLS + CONDITION_CALLS + MAX_VERIFY_CALLS  # = 28, plan E3b
MAX_REFINE_CALLS = (
    12  # D-041: one zoom call per final damage (~8 per car seen); more items keep the detect box
)
CONDITION_MIN_CONF = 0.6  # guess; sweep 0.5/0.6/0.7 offline on the cached tune replies (plan E3b)
CONDITION_RUN_GAP_S = (
    3 * DEFAULT_SAMPLE_INTERVAL_S
)  # guess: a gap this long is a new pass, not a dropped sample
MAX_PARALLEL_CALLS = 4  # plan s.1 / llm-client rule: respect provider rate limits
SURVEY_MAX_THUMBNAILS = 16  # plan s.1
SURVEY_LONG_EDGE_PX = 512  # plan s.1
VERIFY_CROP_FRAMES = 2  # plan s.1: native crops of the best 2 frames
SAME_DAMAGE_CENTRE_DIST = 0.15  # guess: overlap-frame reads closer than this (normalised) are one damage
QUALITY_PENALTY_PER_FLAG = (
    0.1  # guess: each video-quality flag (blurry/dark/overexposed) costs 10% confidence
)
QUALITY_FACTOR_MIN = 0.5  # guess: video quality never removes more than half of the confidence
HERO_FULL_CAR_VIEW_BONUS = 1.0  # prefer views that show a whole flank/corner (guess)
HERO_SURVEY_BONUS = 2.0  # the survey's own pick wins when it is valid (guess)
MAX_REASON_CHARS = 200
MIN_BBOX_SIDE = 1e-4  # a clamped box thinner than this (normalised) is dropped

_FULL_CAR_VIEWS = frozenset({ViewKind.SIDE, ViewKind.FRONT_CORNER, ViewKind.REAR_CORNER})
_ANCHOR_VIEWS = frozenset({ViewKind.FRONT, ViewKind.REAR})
# Parts that a front/rear view shows on both sides of the car (all their canonical sides become visible).
_FRONT_REAR_VISIBLE = frozenset(
    {CarPart.FRONT_BUMPER, CarPart.REAR_BUMPER, CarPart.HEADLIGHT, CarPart.TAILLIGHT, CarPart.MIRROR}
)
_SIDES_BY_PART: dict[CarPart, tuple[Side | None, ...]] = {}
for _zone in CANONICAL_ZONES:
    _SIDES_BY_PART.setdefault(_zone.part, ())
    _SIDES_BY_PART[_zone.part] = (*_SIDES_BY_PART[_zone.part], _zone.side)
# Single-position parts: no left/right to resolve (consistent with CANONICAL_ZONES; the grille is one centre part).
_CENTRAL_PARTS = frozenset(
    {part for part, sides in _SIDES_BY_PART.items() if all(s is None for s in sides)} | {CarPart.GRILLE}
)

M = TypeVar("M", bound=BaseModel)
Item = TypeVar("Item")


class CallBudgetExceeded(RodiError):
    """A code path tried to exceed ``MAX_CALLS_PER_VIDEO`` (bug guard, never expected)."""


class _Fail(StrEnum):
    REFUSED = "refused"
    INVALID = "invalid"
    SERVICE = "service"


@dataclass(frozen=True)
class _Reply(Generic[M]):
    value: M | None
    fail: _Fail | None = None
    model: str | None = None


class _Budget:
    """Thread-safe counter of model calls; raises instead of exceeding the hard cap."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._used = 0
        self._lock = threading.Lock()

    def take(self) -> None:
        with self._lock:
            if self._used >= self._limit:
                raise CallBudgetExceeded(f"more than {self._limit} model calls for one video")
            self._used += 1

    @property
    def used(self) -> int:
        return self._used


@dataclass(frozen=True)
class _Context:
    client: VisionLLM
    budget: _Budget
    frames: tuple[SelectedFrame, ...]
    workers: int
    detect_client: VisionLLM | None = None  # per-stage override (E5); None = ``client``
    condition_client: VisionLLM | None = None


@dataclass(frozen=True)
class BatchPlan:
    """Frame-index batches for the detect calls and how many frames no batch covers."""

    batches: tuple[tuple[int, ...], ...]
    skipped_frames: int


def _windows(n_frames: int, size: int, stride: int) -> list[tuple[int, ...]]:
    if n_frames <= size:
        return [tuple(range(n_frames))]
    starts = list(range(0, n_frames - size + 1, stride))
    if starts[-1] + size < n_frames:
        starts.append(n_frames - size)  # the tail is always covered
    return [tuple(range(s, s + size)) for s in starts]


def plan_batches(n_frames: int) -> BatchPlan:
    """Batches of ``DETECT_BATCH_FRAMES`` (grown up to ``MAX_DETECT_FRAMES``) so that <= ``MAX_DETECT_CALLS`` cover
    every frame; only when even that is not enough are the trailing frames skipped (reported, never silent)."""
    if n_frames <= 0:
        return BatchPlan((), 0)
    batches: list[tuple[int, ...]] = []
    for size in range(DETECT_BATCH_FRAMES, MAX_DETECT_FRAMES + 1):
        batches = _windows(n_frames, size, size - DETECT_OVERLAP_FRAMES)
        if len(batches) <= MAX_DETECT_CALLS:
            return BatchPlan(tuple(batches), 0)
    kept = batches[:MAX_DETECT_CALLS]
    covered = len({i for batch in kept for i in batch})
    return BatchPlan(tuple(kept), n_frames - covered)


# ----------------------------------------------------------------------------------------------- model calls


def _ask(
    ctx: _Context,
    *,
    prompt: str,
    images: Sequence[ImageInput],
    schema: type[M],
    version: str,
    client: VisionLLM | None = None,
) -> _Reply[M]:
    """One counted model call; every provider failure becomes a typed reply (never raises, except the budget)."""
    ctx.budget.take()
    llm = client if client is not None else ctx.client
    try:
        value = llm.generate_structured(prompt=prompt, images=images, schema=schema, prompt_version=version)
    except ProviderRefusalError as exc:
        logger.warning("%s call refused: %s", schema.__name__, describe_error("model", exc))
        return _Reply(None, _Fail.REFUSED)
    except (ValidationError, LLMOutputInvalidError) as exc:
        logger.warning("%s call returned invalid output: %s", schema.__name__, describe_error("model", exc))
        return _Reply(None, _Fail.INVALID)
    except ExternalServiceError as exc:
        logger.warning("%s call failed: %s", schema.__name__, describe_error("model", exc))
        return _Reply(None, _Fail.SERVICE)
    return _Reply(value, None, llm.model_id)  # read after the call: fallback may change the model


def _map_ordered(
    fn: Callable[[Item], _Reply[BaseModel]], items: Sequence[Item], workers: int
) -> list[_Reply[BaseModel]]:
    """Apply ``fn`` to every item; results in input order (determinism) whatever the thread timing."""
    if workers <= 1 or len(items) <= 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, items))


# -------------------------------------------------------------------------------------------------- survey


def _survey_indices(n_frames: int) -> list[int]:
    count = min(SURVEY_MAX_THUMBNAILS, MAX_SURVEY_FRAMES, n_frames)
    if count <= 1:
        return list(range(count))
    return sorted({round(i * (n_frames - 1) / (count - 1)) for i in range(count)})


def _thumbnail(frame: SelectedFrame) -> ImageInput:
    img = decode_jpeg(frame)
    height_px, width_px = img.shape[:2]
    scale = SURVEY_LONG_EDGE_PX / max(height_px, width_px)
    if scale < 1.0:
        size = (max(1, round(width_px * scale)), max(1, round(height_px * scale)))
        img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
    return ImageInput(encode_jpeg(img))


def _run_survey(ctx: _Context) -> tuple[_Reply[SurveyRead], list[int]]:
    indices = _survey_indices(len(ctx.frames))
    try:
        images = [_thumbnail(ctx.frames[i]) for i in indices]
    except (InputQualityError, cv2.error):
        logger.warning("survey thumbnails could not be built")
        return _Reply(None, _Fail.INVALID), indices
    labels = [FrameLabel(i, ctx.frames[i].t_s) for i in indices]
    reply = _ask(
        ctx,
        prompt=build_survey_prompt(labels),
        images=images,
        schema=SurveyRead,
        version=SURVEY_PROMPT_VERSION,
    )
    return reply, indices


# -------------------------------------------------------------------------------------------------- detect


@dataclass
class _Detection:
    reads: dict[int, FrameRead] = field(default_factory=dict)  # frame index -> merged read
    batches_total: int = 0
    batches_failed: int = 0
    failures: Counter[_Fail] = field(default_factory=Counter)
    models: list[str] = field(default_factory=list)
    dropped_boxes: int = 0
    unexpected_frames: int = 0


def _clamp_bbox(bbox: Sequence[float]) -> list[float] | None:
    """Clip a (valid, slightly overshooting) box to the frame; ``None`` when nothing sensible is left."""
    x, y, w, h = bbox
    x0, y0 = max(0.0, x), max(0.0, y)
    x1, y1 = min(1.0, x + w), min(1.0, y + h)
    if x1 - x0 < MIN_BBOX_SIDE or y1 - y0 < MIN_BBOX_SIDE:
        return None
    return [x0, y0, x1 - x0, y1 - y0]


def _usable_damages(read: FrameRead) -> tuple[list[DamageRead], int]:
    kept: list[DamageRead] = []
    dropped = 0
    for damage in read.damages:
        box = _clamp_bbox(damage.bbox) if damage.bbox_is_valid() else None
        if box is None:
            dropped += 1
            continue
        kept.append(damage.model_copy(update={"bbox": box}))
    return kept, dropped


def _centre(damage: DamageRead) -> tuple[float, float]:
    x, y, w, h = damage.bbox
    return x + w / 2, y + h / 2


def _same_damage(a: DamageRead, b: DamageRead) -> bool:
    if a.part is not b.part or a.damage_type is not b.damage_type:
        return False
    (ax, ay), (bx, by) = _centre(a), _centre(b)
    return abs(ax - bx) < SAME_DAMAGE_CENTRE_DIST and abs(ay - by) < SAME_DAMAGE_CENTRE_DIST


def _merge_read(existing: FrameRead, new: FrameRead) -> FrameRead:
    """A frame seen by two overlapping batches: first read keeps the view, damages are the union."""
    damages = list(existing.damages)
    damages.extend(d for d in new.damages if not any(_same_damage(d, e) for e in damages))
    return existing.model_copy(update={"damages": damages})


def _absorb(det: _Detection, batch: tuple[int, ...], reply: _Reply[DetectBatchRead]) -> None:
    """Fold one batch reply into ``det``; a reply without any frame we sent counts as an invalid answer."""
    fail = reply.fail
    batch_read = reply.value
    accepted: dict[int, FrameRead] = {}
    if batch_read is not None:
        det.unexpected_frames += len(batch_read.unexpected_frame_numbers(batch))
        for read in batch_read.frames:
            if read.frame_no in batch and read.frame_no not in accepted:
                damages, dropped = _usable_damages(read)
                det.dropped_boxes += dropped
                accepted[read.frame_no] = read.model_copy(update={"damages": damages})
        if not accepted:
            fail = _Fail.INVALID
    if fail is not None or batch_read is None:
        det.batches_failed += 1
        det.failures[fail or _Fail.INVALID] += 1
        return
    if reply.model:
        det.models.append(reply.model)
    for frame_no, read in accepted.items():
        previous = det.reads.get(frame_no)
        det.reads[frame_no] = read if previous is None else _merge_read(previous, read)


def _detect_version() -> str:
    """Configured detect prompt version; an unknown value falls back to the default (logged, never fatal)."""
    version = get_settings().l5_detect_prompt
    if version not in DETECT_PROMPTS:
        logger.warning("unknown L5 detect prompt %r; using %s", version, DETECT_PROMPT_DEFAULT)
        return DETECT_PROMPT_DEFAULT
    return version


def _run_detect(ctx: _Context, plan: BatchPlan, survey: SurveyRead | None) -> _Detection:
    version = _detect_version()
    conditions = [c for c in survey.conditions if c is not Condition.NONE] if survey else []
    paint = survey.paint_colour if survey else PaintColour.UNKNOWN

    def one(batch: tuple[int, ...]) -> _Reply[BaseModel]:
        labels = [FrameLabel(i, ctx.frames[i].t_s) for i in batch]
        return _ask(
            ctx,
            prompt=build_detect_prompt(labels, conditions, paint, version),
            images=[ImageInput(ctx.frames[i].jpeg) for i in batch],
            schema=DetectBatchRead,
            version=version,
            client=ctx.detect_client,
        )

    det = _Detection(batches_total=len(plan.batches))
    replies = _map_ordered(one, plan.batches, ctx.workers)
    for batch, reply in zip(plan.batches, replies, strict=True):
        _absorb(det, batch, reply)  # type: ignore[arg-type]  # one() always asks for DetectBatchRead
    return det


# ----------------------------------------------------------------------------------- candidates / visibility


def _candidate_side(damage: DamageRead, view: ResolvedView) -> tuple[Side | None, float]:
    if damage.part in _CENTRAL_PARTS:
        return None, 1.0
    x, _, w, _ = damage.bbox
    side, conf, _flags = resolve_damage_side(view, x + w / 2, damage.vehicle_side)
    return side, conf


def _build_candidates(
    reads: dict[int, FrameRead], views: dict[int, ResolvedView], frames: Sequence[SelectedFrame]
) -> list[Candidate]:
    out: list[Candidate] = []
    for frame_no in sorted(reads):
        read = reads[frame_no]
        if FrameProblem.NOT_A_CAR in read.image_problems:
            continue
        frame, view = frames[frame_no], views[frame_no]
        for damage in read.damages:
            side, conf = _candidate_side(damage, view)
            out.append(_candidate(damage, frame, frame_no, side, conf, CandidateSource.DETECT))
    return out


def _candidate(
    damage: DamageRead,
    frame: SelectedFrame,
    frame_no: int,
    side: Side | None,
    side_conf: float,
    source: CandidateSource,
) -> Candidate:
    x, y, w, h = damage.bbox
    return Candidate(
        t_s=frame.t_s,
        frame_index=frame_no,
        part=damage.part,
        side=side,
        side_conf=side_conf,
        damage_type=damage.damage_type,
        detail=damage.detail,
        bbox=(x, y, w, h),
        model_conf=damage.confidence,
        lookalike=damage.lookalike_risk is not LookalikeRisk.NONE,
        severity=damage.severity,
        rel_sharpness=_unit(frame.rel_sharpness),
        source=source,
    )


def _unit(value: float) -> float:
    return max(0.0, min(1.0, value))


def _visible_sides(part: CarPart, view: ResolvedView) -> list[Side | None]:
    """Zone sides a frame lets us judge for ``part``: centre parts always, bumpers/lamps in front/rear views."""
    if part in _CENTRAL_PARTS:
        return [None]
    if view.view in _ANCHOR_VIEWS and part in _FRONT_REAR_VISIBLE:
        return list(_SIDES_BY_PART.get(part, ()))
    if view.side is not None and view.side_conf >= SIDE_CONF_MIN:
        return [view.side]
    return []


def _build_visibility(
    reads: dict[int, FrameRead], views: dict[int, ResolvedView], frames: Sequence[SelectedFrame]
) -> Visibility:
    seen: dict[tuple[CarPart, Side | None], list[tuple[float, float]]] = defaultdict(list)
    for frame_no in sorted(reads):
        read = reads[frame_no]
        if FrameProblem.NOT_A_CAR in read.image_problems:
            continue
        frame = frames[frame_no]
        for part in read.visible_parts:
            for side in _visible_sides(part, views[frame_no]):
                seen[(part, side)].append((frame.t_s, _unit(frame.rel_sharpness)))
    return dict(seen)


# ------------------------------------------------------------------------------------------------ condition

# (part, views that show it, max images); plan E3b: one image per pass for lateral parts, two lamps in one front view
CONDITION_TARGETS: tuple[tuple[ConditionPart, frozenset[ViewKind], int], ...] = (
    (ConditionPart.HEADLIGHT, frozenset({ViewKind.FRONT, ViewKind.FRONT_CORNER}), 2),
    (
        ConditionPart.MIRROR,
        frozenset({ViewKind.SIDE, ViewKind.FRONT_CORNER, ViewKind.FRONT, ViewKind.REAR_CORNER}),
        2,
    ),
    (ConditionPart.FRONT_WHEEL, frozenset({ViewKind.SIDE, ViewKind.FRONT_CORNER, ViewKind.WHEEL_CLOSEUP}), 2),
    (ConditionPart.REAR_WHEEL, frozenset({ViewKind.SIDE, ViewKind.REAR_CORNER, ViewKind.WHEEL_CLOSEUP}), 2),
)


def _eligible_condition_frames(
    reads: dict[int, FrameRead], frames: Sequence[SelectedFrame]
) -> dict[int, int]:
    """Frame index -> number of model-reported image problems, for frames usable in the condition call.

    Hard gates are only measured or disqualifying facts: decodable JPEG, measured ``rel_sharpness``, not
    ``NOT_A_CAR``. The other reported problems are a preference (``_run_pick``), never a filter: detect reads
    repeat them across whole batches (a dim garage gives ``too_dark`` on every frame), so filtering on them
    removed every frame of real walk-arounds.
    """
    out: dict[int, int] = {}
    for i, read in reads.items():
        problems = set(read.image_problems)
        if FrameProblem.NOT_A_CAR in problems or not 0 <= i < len(frames):
            continue
        if frames[i].rel_sharpness < SHARP_MIN_REL or not frames[i].jpeg:
            continue
        out[i] = len(problems)
    return out


def _split_runs(indices: Sequence[int], frames: Sequence[SelectedFrame]) -> list[list[int]]:
    runs: list[list[int]] = []
    for i in sorted(indices, key=lambda k: (frames[k].t_s, k)):
        if runs and frames[i].t_s - frames[runs[-1][-1]].t_s <= CONDITION_RUN_GAP_S:
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def _run_pick(run: Sequence[int], frames: Sequence[SelectedFrame], problems_of: dict[int, int]) -> int:
    """Among the run's frames with the fewest reported problems, the one nearest the run's median time.

    Tie: lower frame index. The preference is per run, so a pass is never dropped for a problem it shares with
    every other pass.
    """
    fewest = min(problems_of[i] for i in run)
    cleanest = [i for i in run if problems_of[i] == fewest]
    median_s = statistics.median(frames[i].t_s for i in run)
    return min(cleanest, key=lambda i: (abs(frames[i].t_s - median_s), i))


def _picks_for_target(
    part: ConditionPart,
    allowed: frozenset[ViewKind],
    limit: int,
    reads: dict[int, FrameRead],
    views: dict[int, ResolvedView],
    frames: Sequence[SelectedFrame],
    problems_of: dict[int, int],
) -> list[int]:
    """Frame indices for one part: longest runs first (tie: earlier), one frame per run, lamps prefer FRONT."""
    shows = [
        i
        for i, read in reads.items()
        if i in problems_of
        and part.car_part in read.visible_parts
        and i in views
        and views[i].view in allowed
    ]
    groups = [shows]
    if part is ConditionPart.HEADLIGHT:
        groups = [
            [i for i in shows if views[i].view is ViewKind.FRONT],
            [i for i in shows if views[i].view is not ViewKind.FRONT],
        ]
    picks: list[int] = []
    for group in groups:
        runs = sorted(_split_runs(group, frames), key=lambda r: (-len(r), frames[r[0]].t_s, r[0]))
        for run in runs:
            if len(picks) < limit:
                picks.append(_run_pick(run, frames, problems_of))
    return picks


def pick_condition_images(
    reads: dict[int, FrameRead], views: dict[int, ResolvedView], frames: Sequence[SelectedFrame]
) -> list[ConditionImage]:
    """<= ``MAX_CONDITION_IMAGES`` already-selected frames showing lamps, mirrors and wheels, sorted by frame.

    Uses the detect reads (``visible_parts`` + resolved view), never ``Visibility``. Pure and deterministic; an
    empty list means "nothing worth a call".
    """
    problems_of = _eligible_condition_frames(reads, frames)
    parts_by_frame: dict[int, list[ConditionPart]] = {}
    for part, allowed, limit in CONDITION_TARGETS:
        for i in _picks_for_target(part, allowed, limit, reads, views, frames, problems_of):
            if i in parts_by_frame or len(parts_by_frame) < MAX_CONDITION_IMAGES:
                parts_by_frame.setdefault(i, []).append(part)
    return [
        ConditionImage(i, frames[i].t_s, views[i].view, tuple(parts_by_frame[i]))
        for i in sorted(parts_by_frame)
    ]


@dataclass
class _ConditionOutcome:
    candidates: list[Candidate] = field(default_factory=list)
    failures: Counter[_Fail] = field(default_factory=Counter)
    models: list[str] = field(default_factory=list)
    ignored: int = 0
    ran: bool = False
    verdicts: str = ""  # "<part>:<verdict>=<n>,..." sorted (traceability in meta; extra holds scalars only)


def _condition_side(
    part: ConditionPart, both_units: bool | None, view: ResolvedView, damage: DamageRead
) -> tuple[Side | None, float]:
    if both_units is True and part.car_part in SYMMETRIC_PARTS:
        return Side.BOTH, 1.0 if view.view in _ANCHOR_VIEWS else SIDE_CONFLICT_CONF
    return _candidate_side(damage, view)


def _condition_candidates(
    read: ConditionRead,
    images: Sequence[ConditionImage],
    views: dict[int, ResolvedView],
    frames: Sequence[SelectedFrame],
) -> tuple[list[Candidate], int]:
    """Validated defects as candidates plus the number of judgements ignored (never silent)."""
    out: list[Candidate] = []
    seen: set[tuple[int, ConditionPart]] = set()
    ignored = 0
    for j in read.judgements:
        image = images[j.image_no - 1] if j.image_no <= len(images) else None
        key = (j.image_no, j.part)
        if image is None or j.part not in image.parts or key in seen:
            ignored += 1
            continue
        seen.add(key)
        if j.verdict is not ConditionVerdict.DEFECT:
            continue
        box = _clamp_bbox(j.bbox) if j.bbox is not None and bbox_in_frame(j.bbox) else None
        if box is None or j.confidence < CONDITION_MIN_CONF:
            ignored += 1
            continue
        damage = DamageRead(
            part=j.part.car_part,
            vehicle_side=None,
            detail=DamageDetail.NONE,
            damage_type=CONDITION_DEFECT[j.part],
            bbox=box,
            confidence=j.confidence,
            lookalike_risk=j.lookalike_risk,
            severity=Severity.MINOR,
        )
        view = views[image.frame_no]
        side, conf = _condition_side(j.part, j.both_units_affected, view, damage)
        out.append(
            _candidate(damage, frames[image.frame_no], image.frame_no, side, conf, CandidateSource.CONDITION)
        )
    return out, ignored


def _run_condition(
    ctx: _Context,
    images: Sequence[ConditionImage],
    views: dict[int, ResolvedView],
    conditions: Sequence[Condition],
    paint: PaintColour,
) -> _ConditionOutcome:
    """The one condition call (typed failures, never raises except the budget guard)."""
    out = _ConditionOutcome(ran=True)
    reply = _ask(
        ctx,
        prompt=build_condition_prompt(images, conditions, paint),
        images=[ImageInput(ctx.frames[i.frame_no].jpeg) for i in images],
        schema=ConditionRead,
        version=CONDITION_PROMPT_VERSION,
        client=ctx.condition_client,
    )
    read = reply.value
    if not isinstance(read, ConditionRead):
        out.failures[reply.fail or _Fail.INVALID] += 1
        return out
    if reply.model:
        out.models.append(reply.model)
    out.candidates, out.ignored = _condition_candidates(read, images, views, ctx.frames)
    counts = Counter(f"{j.part.value}:{j.verdict.value}" for j in read.judgements)
    out.verdicts = ",".join(f"{k}={n}" for k, n in sorted(counts.items()))
    return out


# ---------------------------------------------------------------------------------------------------- verify


@dataclass
class _VerifyOutcome:
    verifications: dict[str, Verification] = field(default_factory=dict)
    attempted: int = 0
    skipped_for_cap: int = 0
    demoted: int = 0  # not_damage verdicts kept as pending (promote_only mode)
    failures: Counter[_Fail] = field(default_factory=Counter)
    models: list[str] = field(default_factory=list)


def _bbox_of(candidate: Candidate) -> BBox:
    x, y, w, h = candidate.bbox
    return BBox(x=x, y=y, w=w, h=h)


def _distinct_best(cl: Cluster, limit: int, *, detect_only: bool = False) -> list[Candidate]:
    picks: list[Candidate] = []
    for cand in best_candidates(cl, limit=len(cl.candidates)):
        if detect_only and cand.source is not CandidateSource.DETECT:
            continue
        if all(p.frame_index != cand.frame_index for p in picks):
            picks.append(cand)
        if len(picks) == limit:
            break
    return picks


def _verify_inputs(
    frames: Sequence[SelectedFrame], picks: Sequence[Candidate]
) -> tuple[list[ImageInput], list[FrameLabel]]:
    """Box-drawn best frame, then native crops (upscaled) of the best frames: bytes differ from the detect call."""
    images: list[ImageInput] = []
    labels: list[FrameLabel] = []
    for rank, cand in enumerate(picks):
        frame = frames[cand.frame_index]
        img, bbox = decode_jpeg(frame), _bbox_of(cand)
        label = FrameLabel(cand.frame_index, frame.t_s)
        if rank == 0:
            images.append(ImageInput(draw_box_view(img, bbox)))
            labels.append(label)
        images.append(ImageInput(encode_jpeg(upscale_for_verify(make_crop(img, bbox)))))
        labels.append(label)
    return images, labels


def _verify_one(ctx: _Context, cl: Cluster) -> _Reply[BaseModel]:
    picks = _distinct_best(cl, VERIFY_CROP_FRAMES, detect_only=True)
    try:
        images, labels = _verify_inputs(ctx.frames, picks)
    except (InputQualityError, cv2.error):
        logger.warning("verify inputs could not be built for %s", cl.ref)
        return _Reply(None, _Fail.INVALID)
    return _ask(
        ctx,
        prompt=build_verify_prompt(cl.part, picks[0].damage_type, labels),
        images=images,
        schema=VerifyRead,
        version=VERIFY_PROMPT_VERSION,
    )


def _select_for_verify(
    clusters: Sequence[Cluster], visibility: Visibility, conditions: Sequence[Condition]
) -> tuple[list[Cluster], int]:
    """Clusters worth a verify call, best provisional score first, capped; plus how many the cap left out."""
    scored = [
        (score(cl, visibility, None, conditions), cl) for cl in clusters if cl.n_detect_frames > 0
    ]  # E3b: condition-only items are never verified (never confirmed either)
    worth = [(s, cl) for s, cl in scored if s + W_VERIFY >= DROP_BELOW]  # cannot be rescued: no call spent
    worth.sort(key=lambda item: (-item[0], item[1].ref))
    chosen = [cl for _, cl in worth[:MAX_VERIFY_CALLS]]
    return chosen, len(worth) - len(chosen)


def _run_verify(
    ctx: _Context, clusters: Sequence[Cluster], visibility: Visibility, conditions: Sequence[Condition]
) -> _VerifyOutcome:
    chosen, skipped = _select_for_verify(clusters, visibility, conditions)
    out = _VerifyOutcome(attempted=len(chosen), skipped_for_cap=skipped)
    replies = _map_ordered(lambda cl: _verify_one(ctx, cl), chosen, ctx.workers)
    promote_only = get_settings().l5_verify_mode == "promote_only"
    for cl, reply in zip(chosen, replies, strict=True):
        read = reply.value
        if isinstance(read, VerifyRead):
            verdict = read.verdict
            if promote_only and verdict is Verdict.NOT_DAMAGE:
                verdict = Verdict.UNSURE  # a rejection never deletes: the item stays pending (D-006 review)
                out.demoted += 1
            out.verifications[cl.ref] = Verification(cl.ref, verdict, read.confidence)
            if reply.model:
                out.models.append(reply.model)
        else:
            out.failures[reply.fail or _Fail.INVALID] += 1
    return out


# ---------------------------------------------------------------------------------------------------- evidence


def _evidence_name(cl: Cluster, rank: int) -> str:
    side = cl.side.value if cl.side is not None else "none"
    return f"{cl.part.value}-{side}-{cl.family.value}-{rank}"


RefineFn = Callable[[SelectedFrame, BBox, Candidate, Cluster], Refined]


def _make_refiner(ctx: _Context, stats: Counter[str]) -> RefineFn:
    """Zoom-and-ask on the best frame of a damage (refine.py); at most MAX_REFINE_CALLS, then the box stays."""

    def ask(prompt: str, jpeg: bytes) -> RefineRead | None:
        try:
            reply = _ask(
                ctx,
                prompt=prompt,
                images=[ImageInput(jpeg)],
                schema=RefineRead,
                version=REFINE_PROMPT_VERSION,
            )
        except CallBudgetExceeded:
            return None
        return reply.value if isinstance(reply.value, RefineRead) else None

    def refine(frame: SelectedFrame, rough: BBox, cand: Candidate, cl: Cluster) -> Refined:
        if sum(stats.values()) >= MAX_REFINE_CALLS:
            return Refined(RefineOutcome.FAILED, rough)
        result = refine_location(frame, rough, cl.part, cl.side, cand.damage_type, ask)
        stats[result.outcome.value] += 1
        return result

    return refine


def _make_evidence_lookup(
    frames: Sequence[SelectedFrame],
    writer: ArtifactWriter,
    flags_out: list[Flag],
    refine: RefineFn | None = None,
) -> Callable[[Cluster], list[Evidence]]:
    def lookup(cl: Cluster) -> list[Evidence]:
        out: list[Evidence] = []
        for rank, cand in enumerate(_distinct_best(cl, MAX_EVIDENCE)):
            frame = frames[cand.frame_index]
            bbox = _bbox_of(cand)
            if rank == 0 and refine is not None:
                bbox = refine(frame, bbox, cand, cl).bbox  # always a box (D-042)
            evidence, flags = build_evidence(frame, bbox, writer, _evidence_name(cl, len(out) + 1))
            flags_out.extend(flags)
            if evidence is not None:
                out.append(evidence)
        return out

    return lookup


def _choose_hero_evidence(
    frames: Sequence[SelectedFrame],
    views: dict[int, ResolvedView],
    survey_hero: int | None,
    writer: ArtifactWriter,
    flags_out: list[Flag],
) -> Evidence | None:
    candidates: list[tuple[SelectedFrame, float]] = []
    for i, frame in enumerate(frames):
        bonus = HERO_FULL_CAR_VIEW_BONUS if i in views and views[i].view in _FULL_CAR_VIEWS else 0.0
        bonus += HERO_SURVEY_BONUS if i == survey_hero else 0.0
        candidates.append((frame, _unit(frame.rel_sharpness) + bonus))
    hero = choose_hero(candidates)
    if hero is None:
        return None
    ref, flags = writer.write_hero(hero)
    flags_out.extend(flags)
    if ref is None:
        return None
    return Evidence(timestamp_s=hero.t_s, frame_ref=ref, sharpness=hero.sharpness)


# ------------------------------------------------------------------------------------------------- envelope


def _sha256_file(path: Path) -> str | None:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _dedupe(flags: Sequence[Flag]) -> list[Flag]:
    seen: set[tuple[FlagCode, str | None, str | None]] = set()
    out: list[Flag] = []
    for flag in flags:
        key = (flag.code, flag.field, flag.message)
        if key not in seen:
            seen.add(key)
            out.append(flag)
    return out


def _failure_flags(failures: Counter[_Fail], total_calls: int) -> list[Flag]:
    flags: list[Flag] = []
    refused = failures[_Fail.REFUSED]
    failed = failures[_Fail.INVALID] + failures[_Fail.SERVICE]
    if refused:
        flags.append(
            Flag(code=FlagCode.LLM_REFUSED, message=f"{refused} of {total_calls} model calls refused")
        )
    if failed:
        flags.append(Flag(code=FlagCode.LLM_FAILED, message=f"{failed} of {total_calls} model calls failed"))
    return flags


def _quality_factor(selection: FrameSelection) -> float:
    return max(QUALITY_FACTOR_MIN, 1.0 - QUALITY_PENALTY_PER_FLAG * len(selection.quality.flags))


def _meta(
    started: float,
    *,
    sha256: str | None,
    answered: Sequence[str],
    primary_model: str | None,
    extra: dict[str, str | int | float | bool | None],
    condition_ran: bool = False,
    refine_ran: bool = False,
) -> Meta:
    models = sorted(set(answered))
    extra = dict(extra)
    extra["fallback_used"] = primary_model is not None and any(m != primary_model for m in answered)
    if len(models) > 1:
        extra["models"] = ",".join(models)
    return Meta(
        method=METHOD,
        model=answered[-1] if answered else None,
        prompt_version=(
            f"survey={SURVEY_PROMPT_VERSION};detect={_detect_version()};verify={VERIFY_PROMPT_VERSION}"
            + (f";condition={CONDITION_PROMPT_VERSION}" if condition_ran else "")
            + (f";refine={REFINE_PROMPT_VERSION}" if refine_ran else "")
        ),
        input_sha256=[sha256] if sha256 else [],
        elapsed_s=round(time.monotonic() - started, 3),
        extra=extra,
    )


def _failed(
    status: Status, reason: str, flags: Sequence[Flag], meta: Meta, *, element_id: str, kind: InspectionKind
) -> WalkaroundResult:
    base = WalkaroundResult.failed(
        element_id=element_id, kind=kind, status=status, reason=reason, method=METHOD, flags=flags
    )
    return updated(base, meta=meta)


@functools.lru_cache(maxsize=1)
def default_client() -> VisionLLM:
    """One process-wide client (circuit breaker and cache persist across videos). Tests call ``cache_clear()``."""
    return get_llm_client()


_STAGE_CLIENTS: dict[tuple[str, str], VisionLLM] = {}


def _client_for_model(model_id: str) -> VisionLLM:
    """One cached client per (provider, model id): same provider/fallback settings, ``vlm_model`` replaced."""
    settings = get_settings()
    key = (settings.vlm_provider, model_id)
    if key not in _STAGE_CLIENTS:
        _STAGE_CLIENTS[key] = get_llm_client(settings.model_copy(update={"vlm_model": model_id}))
    return _STAGE_CLIENTS[key]


def _stage_clients(injected: bool) -> tuple[VisionLLM | None, VisionLLM | None]:
    """(detect, condition) clients for the configured per-stage models; ``None`` = use the default client.
    An injected client (tests) serves every stage, so overrides are ignored then. Raises like ``get_llm_client``."""
    if injected:
        return None, None
    settings = get_settings()
    detect = _client_for_model(settings.l5_detect_model) if settings.l5_detect_model else None
    condition = _client_for_model(settings.l5_condition_model) if settings.l5_condition_model else None
    return detect, condition


def _short(exc: BaseException) -> str:
    if isinstance(exc, RodiError):
        return f"{type(exc).__name__}: {str(exc)[:MAX_REASON_CHARS]}"
    return describe_error("model", exc)


# ------------------------------------------------------------------------------------------------ pipeline


@dataclass(frozen=True)
class _Request:
    element_id: str
    kind: InspectionKind
    started: float
    sha256: str | None


NO_CAR_REASON = "no vehicle visible in the video (survey): zones not judged, review manually"
NO_CAR_UNMEASURABLE_REASON = (
    "no vehicle visible in the video and nothing detected: do the walk-around manually"
)
NO_CAR_MAX_CONFIDENCE = 0.2  # the survey can be wrong, so damages found stay but with little overall trust


def _detect_failure_result(
    det: _Detection, ctx: _Context, req: _Request, survey_failed: bool
) -> WalkaroundResult:
    flags = _failure_flags(det.failures, ctx.budget.used)
    refused = det.failures[_Fail.REFUSED] == det.batches_total
    reason = "the vision model refused to analyse the video" if refused else "no detection call succeeded"
    meta = _meta(
        req.started,
        sha256=req.sha256,
        answered=[],
        primary_model=None,
        extra={"llm_calls": ctx.budget.used, "detect_calls": det.batches_total, "verify_calls": 0},
    )
    logger.warning(
        "L5 %s: all %d detect calls failed (survey_failed=%s)",
        req.element_id,
        det.batches_total,
        survey_failed,
    )
    return _failed(Status.ERROR, reason, flags, meta, element_id=req.element_id, kind=req.kind)


def _analyse(
    video: Path,
    req: _Request,
    selection: FrameSelection,
    llm: VisionLLM,
    workers: int,
    stage_clients: tuple[VisionLLM | None, VisionLLM | None] = (None, None),
) -> WalkaroundResult:
    settings = get_settings()
    frames = selection.frames
    # the condition call only exists with the flag, so without it the cap stays at the 27 of D-016
    call_cap = MAX_CALLS_PER_VIDEO if settings.l5_condition_check else MAX_CALLS_PER_VIDEO - CONDITION_CALLS
    call_cap += MAX_REFINE_CALLS if settings.l5_refine_boxes else 0
    detect_llm, condition_llm = stage_clients
    ctx = _Context(llm, _Budget(call_cap), frames, workers, detect_llm, condition_llm)
    survey_reply, _ = _run_survey(ctx)
    survey = survey_reply.value
    plan = plan_batches(len(frames))
    det = _run_detect(ctx, plan, survey)
    if det.batches_failed == det.batches_total:
        return _detect_failure_result(det, ctx, req, survey_reply.fail is not None)

    reads = det.reads
    views = {
        v.frame_no: v for v in resolve_views([(frames[i].t_s, r) for i, r in sorted(reads.items())], survey)
    }
    conditions = [c for c in survey.conditions if c is not Condition.NONE] if survey else []
    visibility = _build_visibility(reads, views, frames)
    candidates = _build_candidates(reads, views, frames)
    cond = _ConditionOutcome()
    cond_images = pick_condition_images(reads, views, frames) if settings.l5_condition_check else []
    if cond_images:
        paint = survey.paint_colour if survey else PaintColour.UNKNOWN
        cond = _run_condition(ctx, cond_images, views, conditions, paint)
        candidates.extend(cond.candidates)
    clusters = cluster(candidates)
    ver = _run_verify(ctx, clusters, visibility, conditions)

    writer = ArtifactWriter(settings.output_dir, req.element_id, req.sha256 or "")
    write_flags: list[Flag] = []
    refine_stats: Counter[str] = Counter()
    refiner = _make_refiner(ctx, refine_stats) if settings.l5_refine_boxes else None
    items = build_items(
        clusters,
        visibility,
        ver.verifications,
        conditions,
        duration_s=selection.probe.duration_s,
        sample_interval_s=selection.interval_s,
        verification_capped=ver.skipped_for_cap > 0,
        evidence_lookup=_make_evidence_lookup(frames, writer, write_flags, refiner),
    )
    clean, unseen = clean_and_unseen_zones(visibility, clusters)
    no_car = survey is not None and not survey.car_visible
    if no_car:
        # never declare zones clean about a car nobody saw; what detect did find stays, but only as pending
        unseen = [z for z in CANONICAL_ZONES if z in clean or z in unseen]
        clean = []
        items = [updated(i, status=DamageStatus.PENDING_VERIFICATION) for i in items]
    survey_hero = survey.hero_frame_no if survey else None
    hero = _choose_hero_evidence(frames, views, survey_hero, writer, write_flags)

    failures = (
        det.failures
        + ver.failures
        + cond.failures
        + (Counter({survey_reply.fail: 1}) if survey_reply.fail else Counter())
    )
    survey_models = [survey_reply.model] if survey_reply.model else []
    answered = [*survey_models, *det.models, *cond.models, *ver.models]
    detect_share = det.batches_failed / det.batches_total
    coverage = 1.0 - len(unseen) / len(CANONICAL_ZONES)
    confidence = _unit(coverage * (1.0 - detect_share) * _quality_factor(selection))
    flags = [*selection.quality.flags, *_failure_flags(failures, ctx.budget.used)]
    if survey is not None and not survey.car_visible:
        flags.append(Flag(code=FlagCode.OBJECT_NOT_FOUND, message="the survey did not see a vehicle"))
    if plan.skipped_frames:
        flags.append(
            Flag(
                code=FlagCode.PARTIAL_VIEW, message=f"{plan.skipped_frames} frames not analysed (call limit)"
            )
        )
    if det.dropped_boxes or det.unexpected_frames or cond.ignored:
        message = (
            f"ignored {det.dropped_boxes} invalid boxes and {det.unexpected_frames} unexpected frame reads"
        )
        if cond.ignored:
            message += f" and {cond.ignored} unusable condition judgements"
        flags.append(Flag(code=FlagCode.OTHER, message=message))
    flags.extend(write_flags)
    any_failure = sum(failures.values()) > 0
    pending = any(i.status.value == "pending_verification" for i in items)
    meta = _meta(
        req.started,
        sha256=req.sha256,
        answered=answered,
        primary_model=getattr(llm, "primary_model_id", None),
        extra={
            "llm_calls": ctx.budget.used,
            "detect_calls": det.batches_total,
            "verify_calls": ver.attempted,
            "verify_mode": settings.l5_verify_mode,
            "verify_rejections_kept": ver.demoted,
            "frames_analysed": len(reads),
            "skipped_frames": plan.skipped_frames,
            **({"detect_model": detect_llm.model_id} if detect_llm is not None else {}),
            **(
                {"condition_model": condition_llm.model_id}
                if condition_llm is not None and settings.l5_condition_check
                else {}
            ),
            **(
                {f"refine_{o.value}": refine_stats[o.value] for o in RefineOutcome}
                if settings.l5_refine_boxes
                else {}
            ),
            **(
                {
                    "condition_calls": int(cond.ran),
                    "condition_ignored": cond.ignored,
                    "condition_verdicts": cond.verdicts,
                }
                if settings.l5_condition_check
                else {}
            ),
        },
        condition_ran=cond.ran,
        refine_ran=sum(refine_stats.values()) > 0,
    )
    if no_car and not clusters:
        return _failed(
            Status.UNMEASURABLE, NO_CAR_UNMEASURABLE_REASON, _dedupe(flags), meta,
            element_id=req.element_id, kind=req.kind,
        )  # fmt: skip
    reason = _low_confidence_reason(det, ver, survey_reply.fail, cond) if any_failure else None
    if no_car:
        reason = NO_CAR_REASON + (f"; {reason}" if reason else "")
    return WalkaroundResult(
        element_id=req.element_id,
        kind=req.kind,
        status=Status.LOW_CONFIDENCE if any_failure or no_car else Status.OK,
        confidence=min(confidence, NO_CAR_MAX_CONFIDENCE) if no_car else confidence,
        needs_verification=any_failure or pending or bool(unseen) or no_car,
        flags=_dedupe(flags),
        reason=reason,
        meta=meta,
        video=VideoInfo(
            filename=video.name,
            duration_s=selection.probe.duration_s,
            fps=selection.probe.fps,
            width_px=selection.probe.width_px,
            height_px=selection.probe.height_px,
            frames_analysed=len(reads),
        ),
        damages=items,
        clean_zones=clean,
        unseen_zones=unseen,
        hero_frame=hero,
    )


def _low_confidence_reason(
    det: _Detection, ver: _VerifyOutcome, survey_fail: _Fail | None, cond: _ConditionOutcome
) -> str:
    parts: list[str] = []
    if det.batches_failed:
        parts.append(
            f"{det.batches_failed} of {det.batches_total} detection calls failed (zones not covered are unseen)"
        )
    if sum(ver.failures.values()):
        parts.append(f"{sum(ver.failures.values())} verification calls failed (items stay pending)")
    if survey_fail is not None:
        parts.append("survey call failed (side confidence is lower)")
    if sum(cond.failures.values()):
        parts.append("condition check failed (lamps, mirrors and wheels only checked by the general pass)")
    return "needs verification: " + "; ".join(parts)


def analyse_video(
    video: Path,
    *,
    element_id: str,
    kind: InspectionKind = InspectionKind.CHECK_IN,
    client: VisionLLM | None = None,
    workers: int = MAX_PARALLEL_CALLS,
) -> WalkaroundResult:
    """Full L5 analysis of one video; ``client`` defaults to ``default_client()``. Never raises."""
    started = time.monotonic()
    path = Path(video)
    sha256: str | None = None
    try:
        sha256 = _sha256_file(path)
        req = _Request(element_id, kind, started, sha256)
        try:
            selection = select_frames(path, max_upload_mb=get_settings().max_upload_mb)
        except InputQualityError as exc:
            meta = _meta(started, sha256=sha256, answered=[], primary_model=None, extra={"llm_calls": 0})
            return _failed(
                Status.UNMEASURABLE, str(exc)[:MAX_REASON_CHARS], [], meta, element_id=element_id, kind=kind
            )
        try:
            llm = client if client is not None else default_client()
            stage_clients = _stage_clients(injected=client is not None)
        except Exception as exc:  # provider config/key problems vary by SDK; typed result below
            logger.warning("vision client unavailable: %s", _short(exc))
            meta = _meta(started, sha256=sha256, answered=[], primary_model=None, extra={"llm_calls": 0})
            flag = Flag(code=FlagCode.LLM_FAILED, message="vision model not available")
            return _failed(
                Status.ERROR, f"vision model not available ({_short(exc)})", [flag], meta,
                element_id=element_id, kind=kind,
            )  # fmt: skip
        return _analyse(path, req, selection, llm, workers, stage_clients)
    except Exception as exc:
        logger.exception("analyse_walkaround failed for %s", element_id)
        meta = _meta(started, sha256=sha256, answered=[], primary_model=None, extra={})
        return _failed(
            Status.ERROR, f"internal error: {type(exc).__name__}", [], meta, element_id=element_id, kind=kind
        )


def analyse_walkaround(
    video: Path, *, element_id: str, kind: InspectionKind = InspectionKind.CHECK_IN
) -> WalkaroundResult:
    """Registry entry point (``WalkaroundAnalyser``): analyse one walk-around video with the configured client."""
    return analyse_video(video, element_id=element_id, kind=kind)
