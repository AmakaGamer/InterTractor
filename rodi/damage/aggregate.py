"""Deterministic aggregation of per-frame damage candidates into ``DamageItem``s (plan A-l5-engine, section 3).

Pipeline (all pure functions, no I/O, no LLM):
``cluster`` -> ``score`` (pre-verification, to prioritise verify calls) -> verify (outside) -> ``assess`` /
``build_items`` -> ``clean_and_unseen_zones``.

Honesty rules enforced here: a damage is ``confirmed`` only with >= 2 distinct frames, a positive verification
and a trusted side; anything else is ``pending_verification`` or dropped. Model free text never reaches the
output: descriptions are templates over closed enums.

Every numeric constant is a GUESS to be calibrated on the 4 tuning cars (never on the held-out car).
"""

from __future__ import annotations

import enum
import logging
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from rodi.contracts import (
    CarPart,
    CarZone,
    DamageItem,
    DamageStatus,
    DamageType,
    Evidence,
    Flag,
    FlagCode,
    Severity,
    Side,
    TimeRange,
)
from rodi.damage.vlm_schema import Condition, DamageDetail, Verdict
from rodi.damage.zones import (
    CANONICAL_ZONES,
    DAMAGE_LABEL_ES,
    DETAIL_BY_HEADLIGHT,
    DETAIL_BY_TAILLIGHT,
    DETAIL_CENTRE,
    DETAIL_CORNER,
    DETAIL_HANDLE,
    DETAIL_LOWER,
    DETAIL_WHEEL_ARCH,
    PART_NEIGHBOURS,
    DamageFamily,
    damage_family,
    diagram_point,
    parts_compatible,
    sides_compatible,
    zone_label_es,
)
from rodi.errors import ContractError

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------------------------------------
# Constants (all: guess, calibrate on tune cars)
# --------------------------------------------------------------------------------------------------------

SCORE_BASE: Final = 0.15  # guess, calibrate on tune cars
W_MODEL_CONF: Final = 0.35  # guess, calibrate on tune cars
W_N_FRAMES: Final = 0.20  # guess, calibrate on tune cars
W_SUPPORT: Final = 0.15  # guess, calibrate on tune cars
W_VERIFY: Final = 0.25  # guess, calibrate on tune cars
W_LOOKALIKE: Final = 0.20  # guess, calibrate on tune cars
W_BLUR: Final = 0.10  # guess, calibrate on tune cars
W_CONDITIONS: Final = 0.05  # guess, calibrate on tune cars
N_FRAMES_SATURATION: Final = (
    3  # frames after which more agreement adds nothing; guess, calibrate on tune cars
)
SUPPORT_UNKNOWN: Final = (
    0.5  # support_ratio when the zone's visibility is unknown; guess, calibrate on tune cars
)

CONFIRM_AT: Final = 0.70  # guess, calibrate on tune cars
MIN_FRAMES_TO_CONFIRM: Final = 2  # guess, calibrate on tune cars
DROP_BELOW: Final = 0.30  # guess, calibrate on tune cars
DROP_NOT_DAMAGE_CONF: Final = 0.70  # verify says not_damage at least this sure => drop; guess, calibrate
SIDE_CONF_MIN: Final = 0.70  # below: never confirmed, description says "lado por confirmar"; plan s.2
LOOKALIKE_FLAG_SHARE: Final = 0.5  # share of lookalike observations that raises a flag; guess, calibrate

SEEN_MERGE_GAP_S: Final = 1.5  # plan s.3
WHOLE_VIDEO_COVERAGE: Final = 0.60  # share of the duration covered by seen ranges; plan s.3
WHOLE_VIDEO_MIN_RANGES: Final = 3  # separate passes; plan s.3
DEFAULT_SAMPLE_INTERVAL_S: Final = 1.0  # spacing of selected frames (S2 targets ~1 frame/s); guess
DETAIL_MIN_SHARE: Final = 0.5  # a sub-location is reported only if this share of observations agree; guess

MIN_SHARP_FRAMES_FOR_CLEAN: Final = 2  # plan S5 row
SHARP_MIN_REL: Final = 0.5  # relative sharpness counted as "sharp enough to judge a zone"; guess, calibrate
# Top surfaces are seen at a grazing angle from a handheld walk-around (~1.7 m): never claimed clean, listed unseen.
# E4c (docs/experiments/l5.md): on the tune cars half of the "clean" bonnet/roof claims hid a real damage (2 of 4),
# against 9 % for all other zones; more sharp frames did not help (contradictions are on well-seen zones).
NEVER_CLEAN_PARTS: Final = frozenset({CarPart.BONNET, CarPart.ROOF, CarPart.ROOF_EDGE})
# A candidate near a part boundary may belong to the neighbour part (or the next bumper third): its neighbours are
# not claimed clean either, they go to unseen. E5 (docs/experiments/l5.md): on the tune cars this removed 3 of 6
# (gpt-5.4-mini detect) and 6 of 10 (gpt-5.5 detect) contradicted clean claims; only withdraws claims, F1 unchanged.
_BUMPER_THIRDS_ADJACENT: Final = frozenset(
    {(Side.LEFT, Side.CENTRE), (Side.CENTRE, Side.LEFT), (Side.CENTRE, Side.RIGHT), (Side.RIGHT, Side.CENTRE)}
)

# Split-cluster merge rules (plan A-l5-e3, E3a); calibrated on the 4 tune cars only, never on the held-out car.
CENTRE_SIDED_PARTS: Final = frozenset(z.part for z in CANONICAL_ZONES if z.side is Side.CENTRE)  # bumpers
COLOC_CENTRE_DIST: Final = (
    0.12  # normalised bbox-centre distance; E3 tune sweep: same result 0.08-0.15, >= 0.20 loses a TP
)
MIN_COLOC_FRAMES: Final = (
    2  # shared frames needed; E3: flat 1-4 on tune; 2 = same bar as MIN_FRAMES_TO_CONFIRM
)
SIDE_FLIP_GAP_S: Final = 2 * DEFAULT_SAMPLE_INTERVAL_S  # E3: works for >= 1.5 s; tolerates one dropped sample
DISTINCT_SAME_FRAME_DIST: Final = (
    0.30  # guess; safety guard (two damages in one frame), not exercised on tune
)
SIDE_CONFLICT_CONF: Final = (
    0.5  # below SIDE_CONF_MIN: sides disagree so the item is never confirmed; plan A-l5-e3
)

MAX_EVIDENCE: Final = 3  # DamageItem.evidence is best-first, at most this many

SYMMETRIC_PARTS: Final = frozenset({CarPart.HEADLIGHT, CarPart.TAILLIGHT, CarPart.MIRROR})
_REAR_PARTS: Final = frozenset({CarPart.REAR_BUMPER, CarPart.REAR_WING, CarPart.TAILGATE, CarPart.TAILLIGHT})
_FEMININE_PARTS: Final = frozenset(
    {
        CarPart.FRONT_WING,
        CarPart.REAR_WING,
        CarPart.FRONT_DOOR,
        CarPart.REAR_DOOR,
        CarPart.GRILLE,
        CarPart.REAR_WINDOW,
        CarPart.SIDE_WINDOW,
        CarPart.FRONT_WHEEL,
        CarPart.REAR_WHEEL,
        CarPart.FUEL_FLAP,
        CarPart.OTHER,
    }
)
_SEVERITY_RANK: Final = {Severity.UNKNOWN: 0, Severity.MINOR: 1, Severity.MODERATE: 2, Severity.SEVERE: 3}
_CONDITION_FLAGS: Final = {Condition.WET: FlagCode.WET, Condition.DIRTY: FlagCode.DIRTY}
_CONDITIONS_THAT_HURT: Final = frozenset({Condition.WET, Condition.DIRTY, Condition.STRONG_REFLECTIONS})

SIDE_DOUBT_SUFFIX_ES: Final = " (lado por confirmar)"
UNVERIFIED_MESSAGE_ES: Final = "no verificado"

_DETAIL_ES: Final[dict[DamageDetail, str | None]] = {
    DamageDetail.NONE: None,
    DamageDetail.CORNER: DETAIL_CORNER,
    DamageDetail.LOWER: DETAIL_LOWER,
    DamageDetail.CENTRE: DETAIL_CENTRE,
    DamageDetail.WHEEL_ARCH: DETAIL_WHEEL_ARCH,
    DamageDetail.HANDLE: DETAIL_HANDLE,
}

# --------------------------------------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------------------------------------

ZoneKey = tuple[CarPart, Side | None]
Visibility = Mapping[ZoneKey, Sequence[tuple[float, float]]]
"""zone (part, side) -> [(t_s, rel_sharpness)] of the frames where that zone was visible."""

EvidenceLookup = Callable[["Cluster"], Sequence[Evidence]]
"""Returns evidence for a cluster, best first (S6/S7 plug in here; extra items beyond MAX_EVIDENCE are cut)."""


class CandidateSource(enum.StrEnum):
    """Which model call produced an observation (plan A-l5-e3, E3b)."""

    DETECT = "detect"
    CONDITION = "condition"  # one comparative lamps/mirrors/wheels call: one opinion, never corroboration


@dataclass(frozen=True)
class Candidate:
    """One damage observation in one frame, side already resolved geometrically (orientation.py)."""

    t_s: float
    frame_index: int
    part: CarPart
    side: Side | None
    side_conf: float
    damage_type: DamageType
    detail: DamageDetail
    bbox: tuple[float, float, float, float]  # x, y, w, h normalised
    model_conf: float
    lookalike: bool  # model flagged reflection/water/dirt/crease/design line
    severity: Severity
    rel_sharpness: float  # frame sharpness relative to the video's, 0..1
    source: CandidateSource = CandidateSource.DETECT


@dataclass(frozen=True)
class Verification:
    """Result of the second-pass verify call for the cluster with this ``ref``."""

    ref: str
    verdict: Verdict
    confidence: float


class Decision(enum.StrEnum):
    CONFIRMED = "confirmed"
    PENDING = "pending"
    DROP = "drop"


@dataclass(frozen=True)
class Cluster:
    """Observations of one physical damage (same part, side and damage family; any time gap)."""

    part: CarPart
    side: Side | None
    family: DamageFamily
    candidates: tuple[Candidate, ...]  # sorted by (t_s, frame_index)
    side_conf: float = 1.0
    part_doubt: bool = False  # V2 merged neighbouring part labels: the part is uncertain, never confirmed
    side_merged: bool = False  # V3 already merged two sides into this cluster (no chain merges)

    @property
    def ref(self) -> str:
        """Stable key used by ``Verification.ref``."""
        side = self.side.value if self.side is not None else "none"
        return f"{self.part.value}:{side}:{self.family.value}"

    @property
    def n_frames(self) -> int:
        return len({c.frame_index for c in self.candidates})

    @property
    def n_detect_frames(self) -> int:
        """Distinct frames of DETECT observations (condition-call frames never count as corroboration)."""
        return len({c.frame_index for c in self.candidates if c.source is CandidateSource.DETECT})

    @property
    def first_t_s(self) -> float:
        return min(c.t_s for c in self.candidates)

    @property
    def zone_key(self) -> ZoneKey:
        return (self.part, self.side)


@dataclass(frozen=True)
class Assessed:
    cluster: Cluster
    score: float
    decision: Decision
    verification: Verification | None = field(default=None)


# --------------------------------------------------------------------------------------------------------
# Clustering
# --------------------------------------------------------------------------------------------------------


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _sort_key(candidate: Candidate) -> tuple[float, int]:
    return (candidate.t_s, candidate.frame_index)


def _mean_side_conf(candidates: Iterable[Candidate]) -> float:
    values = [c.side_conf for c in candidates]
    return _clip01(sum(values) / len(values)) if values else 0.0


def cluster(candidates: Iterable[Candidate]) -> list[Cluster]:
    """Group candidates into physical damages (deterministic order: first time, then ref).

    Rules: same part + damage family + side; candidates without a side join the only sided group of that
    part/family (if there are several they stay apart: no guessing); LEFT and RIGHT groups of a symmetric part
    (headlight, taillight, mirror) with the same family merge into one ``Side.BOTH`` cluster. A CENTRE side on a
    part without a centre zone (doors, wings...) is an orientation artefact and counts as unknown. Finally
    ``merge_split_clusters`` joins clusters that are one physical damage split by labelling artefacts.
    """
    groups: dict[tuple[CarPart, DamageFamily], dict[Side | None, list[Candidate]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for cand in map(_fix_impossible_centre, candidates):
        groups[(cand.part, damage_family(cand.damage_type))][cand.side].append(cand)

    clusters: list[Cluster] = []
    for (part, family), by_side in groups.items():
        if part in SYMMETRIC_PARTS and Side.BOTH in by_side:
            _absorb_into_both(by_side)
        sided = [s for s in by_side if s is not None]
        if None in by_side and len(sided) == 1:
            by_side[sided[0]].extend(by_side.pop(None))
        if part in SYMMETRIC_PARTS and Side.LEFT in by_side and Side.RIGHT in by_side:
            left, right = by_side.pop(Side.LEFT), by_side.pop(Side.RIGHT)
            both = [*left, *right]
            side_conf = min(_mean_side_conf(left), _mean_side_conf(right))
            clusters.append(Cluster(part, Side.BOTH, family, tuple(sorted(both, key=_sort_key)), side_conf))
        for side, members in by_side.items():
            ordered = tuple(sorted(members, key=_sort_key))
            clusters.append(Cluster(part, side, family, ordered, _mean_side_conf(ordered)))
    return merge_split_clusters(clusters)


def _absorb_into_both(by_side: dict[Side | None, list[Candidate]]) -> None:
    """A BOTH group (both lamps/mirrors judged together) takes the LEFT and RIGHT groups of the same family.

    Today only the condition call emits ``Side.BOTH``; the detect path never does, so detect-only output is unchanged.
    """
    for side in (Side.LEFT, Side.RIGHT):
        by_side[Side.BOTH].extend(by_side.pop(side, []))


def _fix_impossible_centre(cand: Candidate) -> Candidate:
    """V1: CENTRE on a part with no centre zone is meaningless; treat the side as unknown."""
    if cand.side is Side.CENTRE and cand.part not in CENTRE_SIDED_PARTS:
        return replace(cand, side=None, side_conf=0.0)
    return cand


def _centre(cand: Candidate) -> tuple[float, float]:
    x, y, w, h = cand.bbox
    return (x + w / 2, y + h / 2)


def _dist(a: Candidate, b: Candidate) -> float:
    (ax, ay), (bx, by) = _centre(a), _centre(b)
    return float(((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5)


def _by_frame(cl: Cluster) -> dict[int, list[Candidate]]:
    frames: dict[int, list[Candidate]] = defaultdict(list)
    for c in cl.candidates:
        frames[c.frame_index].append(c)
    return frames


def _coloc_frames(a: Cluster, b: Cluster) -> int:
    """Number of frames in which a candidate of ``a`` and one of ``b`` have (nearly) the same bbox centre."""
    in_a = _by_frame(a)
    return len(
        {
            c.frame_index
            for c in b.candidates
            if any(_dist(c, o) <= COLOC_CENTRE_DIST for o in in_a.get(c.frame_index, ()))
        }
    )


def _apart_in_a_shared_frame(a: Cluster, b: Cluster) -> bool:
    """True if some shared frame shows the two clusters at different spots (two damages visible at once)."""
    in_a = _by_frame(a)
    return any(
        all(_dist(c, o) > COLOC_CENTRE_DIST for o in in_a[c.frame_index])
        for c in b.candidates
        if c.frame_index in in_a
    )


def _min_gap_s(a: Cluster, b: Cluster) -> float:
    """Smallest time distance between any observation of ``a`` and any of ``b`` (0 when they overlap)."""
    return min(abs(x.t_s - y.t_s) for x in a.candidates for y in b.candidates)


def _weight(cl: Cluster) -> float:
    return sum(c.model_conf for c in cl.candidates)


def _side_vote(a: Cluster, b: Cluster) -> Side | None:
    votes: dict[Side, float] = defaultdict(float)
    for c in (*a.candidates, *b.candidates):
        if c.side is not None:
            votes[c.side] += c.side_conf
    return min(votes, key=lambda s: (-votes[s], s.value)) if votes else None


def _join(
    a: Cluster,
    b: Cluster,
    part: CarPart,
    side: Side | None,
    side_conf: float,
    *,
    part_doubt: bool = False,
    side_merged: bool = False,
) -> Cluster:
    cands = tuple(sorted((*a.candidates, *b.candidates), key=_sort_key))
    return Cluster(
        part,
        side,
        a.family,
        cands,
        side_conf,
        part_doubt=part_doubt or a.part_doubt or b.part_doubt,
        side_merged=side_merged or a.side_merged or b.side_merged,
    )


def _merge_v2(a: Cluster, b: Cluster) -> Cluster | None:
    """V2: neighbouring-part labels of the same damage (same family and side, co-located in >= 2 frames)."""
    if (
        a.part is b.part
        or a.family != b.family
        or a.side != b.side
        or not parts_compatible(a.part, b.part)
        or _coloc_frames(a, b) < MIN_COLOC_FRAMES
    ):
        return None
    top = min((a, b), key=lambda c: (-_weight(c), c.part.value))
    return _join(a, b, top.part, a.side, min(a.side_conf, b.side_conf), part_doubt=True)


def _merge_v3(a: Cluster, b: Cluster) -> Cluster | None:
    """V3: a bumper whose side flips as the camera turns the corner. At most one such merge per cluster."""
    sides = (a.side, b.side)
    if (
        a.part is not b.part
        or a.part not in CENTRE_SIDED_PARTS
        or a.family != b.family
        or a.side == b.side
        or None in sides
        or Side.BOTH in sides
        or a.side_merged
        or b.side_merged
        or _apart_in_a_shared_frame(a, b)
        or _min_gap_s(a, b) > SIDE_FLIP_GAP_S
    ):
        return None
    conf = min(a.side_conf, b.side_conf, SIDE_CONFLICT_CONF)
    return _join(a, b, a.part, _side_vote(a, b), conf, side_merged=True)


def _by_time(clusters: Iterable[Cluster]) -> list[Cluster]:
    return sorted(clusters, key=lambda c: (c.first_t_s, c.ref))


def _v2_fixed_point(clusters: list[Cluster]) -> list[Cluster]:
    cls = _by_time(clusters)
    merged = True
    while merged:
        merged = False
        for i, a in enumerate(cls):
            for j in range(i + 1, len(cls)):
                new = _merge_v2(a, cls[j])
                if new is not None:
                    cls = _by_time([*cls[:i], *cls[i + 1 : j], *cls[j + 1 :], new])
                    merged = True
                    break
            if merged:
                break
    return cls


def _v3_single_pass(clusters: list[Cluster]) -> list[Cluster]:
    """Each cluster takes part in at most one side-flip merge (no chains L+C then +R), in (time, ref) order."""
    cls = _by_time(clusters)
    used: set[int] = set()
    out: list[Cluster] = []
    for i, a in enumerate(cls):
        if i in used:
            continue
        for j in range(i + 1, len(cls)):
            new = None if j in used else _merge_v3(a, cls[j])
            if new is not None:
                used.add(j)
                a = new
                break
        out.append(a)
    return _by_time(out)


def merge_split_clusters(clusters: Sequence[Cluster]) -> list[Cluster]:
    """Merge clusters that are one physical damage: V2 (cross-part co-location) to a fixed point, then V3.

    V3 (bumper side flip) is a single pass in (first time, ref) order, so the result does not depend on the
    order in which merges are discovered. Pure and deterministic; no candidate is lost or duplicated. Merged V2
    clusters are flagged ``part_doubt`` and merged V3 clusters have ``side_conf <= SIDE_CONFLICT_CONF``: neither
    is ever confirmed. Raises ``ContractError`` if two clusters end up with the same ref (cannot happen: a merge
    keeps the part and side of one of its inputs).
    """
    out = _v3_single_pass(_v2_fixed_point(list(clusters)))
    if len({c.ref for c in out}) != len(out):
        raise ContractError("duplicate cluster ref after merging")
    return out


# --------------------------------------------------------------------------------------------------------
# Features, score, decision
# --------------------------------------------------------------------------------------------------------


def _visible_samples(visibility: Visibility, part: CarPart, side: Side | None) -> dict[float, float]:
    """Distinct visible timestamps (t_s -> best rel_sharpness) of the zone a cluster/zone refers to."""
    if side is Side.BOTH:
        keys = [(part, Side.LEFT), (part, Side.RIGHT), (part, None)]
    elif side is None:
        keys = [k for k in visibility if k[0] is part]
    else:
        keys = [(part, side), (part, None)]
    samples: dict[float, float] = {}
    for key in keys:
        for t_s, sharp in visibility.get(key, ()):
            samples[t_s] = max(sharp, samples.get(t_s, 0.0))
    return samples


def _verification_value(verification: Verification | None) -> float:
    """+conf for damage, -conf for not_damage, 0 for unsure or missing (unverified)."""
    if verification is None:
        return 0.0
    conf = _clip01(verification.confidence)
    if verification.verdict is Verdict.DAMAGE:
        return conf
    if verification.verdict is Verdict.NOT_DAMAGE:
        return -conf
    return 0.0


def score(
    cl: Cluster,
    visibility: Visibility,
    verification: Verification | None,
    conditions: Iterable[Condition] = (),
) -> float:
    """Evidence score in [0, 1] (plan s.3 formula). Never decreases when an agreeing frame is added."""
    cands = cl.candidates
    if not cands:
        return 0.0
    n_frames = cl.n_frames
    mean_conf = _clip01(sum(c.model_conf for c in cands) / len(cands))
    look = sum(1 for c in cands if c.lookalike) / len(cands)
    quality = _clip01(statistics.median(c.rel_sharpness for c in cands))
    n_visible = len(_visible_samples(visibility, cl.part, cl.side))
    support = _clip01(n_frames / max(n_visible, n_frames)) if n_visible else SUPPORT_UNKNOWN
    cond = 1.0 if any(c in _CONDITIONS_THAT_HURT for c in conditions) else 0.0
    raw = (
        SCORE_BASE
        + W_MODEL_CONF * mean_conf
        + W_N_FRAMES * min(n_frames, N_FRAMES_SATURATION) / N_FRAMES_SATURATION
        + W_SUPPORT * support
        + W_VERIFY * _verification_value(verification)
        - W_LOOKALIKE * look
        - W_BLUR * (1.0 - quality)
        - W_CONDITIONS * cond
    )
    return _clip01(raw)


def decide(cl: Cluster, score_value: float, verification: Verification | None) -> Decision:
    """confirmed / pending / drop. Unverified, unsure, single-frame or side-doubtful items are never confirmed."""
    if (
        verification is not None
        and verification.verdict is Verdict.NOT_DAMAGE
        and verification.confidence >= DROP_NOT_DAMAGE_CONF
    ):
        return Decision.DROP
    if score_value < DROP_BELOW:
        return Decision.DROP
    if (
        score_value >= CONFIRM_AT
        and cl.n_frames >= MIN_FRAMES_TO_CONFIRM
        and cl.n_detect_frames >= MIN_FRAMES_TO_CONFIRM  # E3b: condition-only items are never confirmed
        and _verification_value(verification) > 0.0
        and cl.side_conf >= SIDE_CONF_MIN
        and not cl.part_doubt
    ):
        return Decision.CONFIRMED
    return Decision.PENDING


def assess(
    clusters: Iterable[Cluster],
    visibility: Visibility,
    verification: Mapping[str, Verification] | None = None,
    conditions: Iterable[Condition] = (),
) -> list[Assessed]:
    """Score and decide every cluster (dropped ones included, so callers can keep their zones un-clean)."""
    conds = tuple(conditions)
    verifications = verification or {}
    out: list[Assessed] = []
    for cl in clusters:
        ver = verifications.get(cl.ref)
        value = score(cl, visibility, ver, conds)
        out.append(Assessed(cl, value, decide(cl, value, ver), ver))
    return out


# --------------------------------------------------------------------------------------------------------
# Seen ranges
# --------------------------------------------------------------------------------------------------------


def seen_ranges(
    t_values_s: Iterable[float],
    *,
    sample_interval_s: float = DEFAULT_SAMPLE_INTERVAL_S,
    duration_s: float | None = None,
) -> list[TimeRange]:
    """Timestamps merged when closer than SEEN_MERGE_GAP_S, each widened by half a sample interval."""
    times = sorted(set(t_values_s))
    if not times:
        return []
    half = max(sample_interval_s, 0.0) / 2.0
    groups: list[list[float]] = [[times[0]]]
    for t_s in times[1:]:
        if t_s - groups[-1][-1] <= SEEN_MERGE_GAP_S:
            groups[-1].append(t_s)
        else:
            groups.append([t_s])
    ranges: list[TimeRange] = []
    for grp in groups:
        start, end = max(0.0, grp[0] - half), grp[-1] + half
        if duration_s is not None:
            end = min(end, max(duration_s, grp[-1]))
        ranges.append(TimeRange(start_s=start, end_s=max(start, end)))
    return ranges


def is_whole_video(ranges: Sequence[TimeRange], duration_s: float | None) -> bool:
    """RODI's "Todo el vídeo": seen ranges cover >= 60% of the duration or come in >= 3 separate passes."""
    if len(ranges) >= WHOLE_VIDEO_MIN_RANGES:
        return True
    if duration_s is None or duration_s <= 0.0:
        return False
    covered = sum(r.end_s - r.start_s for r in ranges)
    return covered >= WHOLE_VIDEO_COVERAGE * duration_s


# --------------------------------------------------------------------------------------------------------
# Text and zone
# --------------------------------------------------------------------------------------------------------


def _cluster_damage_type(cl: Cluster) -> DamageType:
    weight: dict[DamageType, float] = defaultdict(float)
    for c in cl.candidates:
        weight[c.damage_type] += c.model_conf + 1e-6
    return min(weight, key=lambda t: (-weight[t], t.value))


def _cluster_severity(cl: Cluster) -> Severity:
    return max((c.severity for c in cl.candidates), key=lambda s: _SEVERITY_RANK[s])


def _cluster_detail_es(cl: Cluster) -> str | None:
    counts = Counter(c.detail for c in cl.candidates if c.detail is not DamageDetail.NONE)
    if not counts:
        return None
    top = min(counts, key=lambda d: (-counts[d], d.value))
    if counts[top] < DETAIL_MIN_SHARE * len(cl.candidates):
        return None
    if top is DamageDetail.NEAR_LIGHT:
        return DETAIL_BY_TAILLIGHT if cl.part in _REAR_PARTS else DETAIL_BY_HEADLIGHT
    return _DETAIL_ES[top]


def cluster_zone(cl: Cluster) -> CarZone:
    return CarZone(part=cl.part, side=cl.side, detail_es=_cluster_detail_es(cl))


def describe_es(zone: CarZone, damage_type: DamageType, *, pending: bool, side_doubt: bool) -> str:
    """Deterministic Spanish description from closed vocabularies only."""
    article = "la" if zone.part in _FEMININE_PARTS else "el"
    label = DAMAGE_LABEL_ES[damage_type]
    head = f"Posible {label}" if pending else label[:1].upper() + label[1:]
    text = f"{head} en {article} {zone_label_es(zone)}"
    return text + SIDE_DOUBT_SUFFIX_ES if side_doubt else text


def _flags(assessed: Assessed, conditions: Sequence[Condition], *, capped: bool) -> list[Flag]:
    cl = assessed.cluster
    flags: list[Flag] = []
    if cl.side_conf < SIDE_CONF_MIN:
        flags.append(Flag(code=FlagCode.OTHER, message="lado por confirmar", field="zone.side"))
    if cl.part_doubt:
        flags.append(Flag(code=FlagCode.OTHER, message="pieza por confirmar", field="zone.part"))
    if assessed.verification is None and capped:
        flags.append(Flag(code=FlagCode.OTHER, message=UNVERIFIED_MESSAGE_ES))
    look = sum(1 for c in cl.candidates if c.lookalike) / len(cl.candidates)
    if look >= LOOKALIKE_FLAG_SHARE:
        flags.append(Flag(code=FlagCode.GLARE, message="posible reflejo, suciedad o línea de diseño"))
    flags.extend(Flag(code=code) for cond, code in _CONDITION_FLAGS.items() if cond in conditions)
    return flags


def best_candidates(cl: Cluster, limit: int = MAX_EVIDENCE) -> list[Candidate]:
    """Candidates best first (sharp and confident), for evidence selection. Deterministic."""
    ranked = sorted(cl.candidates, key=lambda c: (-(c.rel_sharpness * c.model_conf), c.t_s, c.frame_index))
    return ranked[:limit]


# --------------------------------------------------------------------------------------------------------
# Items
# --------------------------------------------------------------------------------------------------------


def build_items(
    clusters: Iterable[Cluster],
    visibility: Visibility,
    verification: Mapping[str, Verification] | None = None,
    conditions: Iterable[Condition] = (),
    *,
    duration_s: float | None = None,
    sample_interval_s: float = DEFAULT_SAMPLE_INTERVAL_S,
    verification_capped: bool = False,
    evidence_lookup: EvidenceLookup | None = None,
) -> list[DamageItem]:
    """Contract items for the non-dropped clusters, numbered by (diagram y, x, first time).

    ``damage_id`` follows first-seen order (``d01`` = earliest in the video) and is independent of the pin
    ``number``. ``verification_capped``: unverified items are so because the call cap was hit (adds a flag).
    """
    conds = tuple(conditions)
    kept = [a for a in assess(clusters, visibility, verification, conds) if a.decision is not Decision.DROP]
    by_time = sorted(kept, key=lambda a: (a.cluster.first_t_s, a.cluster.ref))
    ids = {a.cluster.ref: f"d{i:02d}" for i, a in enumerate(by_time, start=1)}

    def pin_order(a: Assessed) -> tuple[int, float, float, float, str]:
        point = diagram_point(cluster_zone(a.cluster))
        if point is None:
            return (1, 0.0, 0.0, a.cluster.first_t_s, a.cluster.ref)
        return (0, point.y, point.x, a.cluster.first_t_s, a.cluster.ref)

    items: list[DamageItem] = []
    for number, a in enumerate(sorted(kept, key=pin_order), start=1):
        cl = a.cluster
        zone = cluster_zone(cl)
        damage_type = _cluster_damage_type(cl)
        confirmed = a.decision is Decision.CONFIRMED
        ranges = seen_ranges(
            (c.t_s for c in cl.candidates), sample_interval_s=sample_interval_s, duration_s=duration_s
        )
        evidence = list(evidence_lookup(cl))[:MAX_EVIDENCE] if evidence_lookup else []
        items.append(
            DamageItem(
                damage_id=ids[cl.ref],
                number=number,
                zone=zone,
                damage_type=damage_type,
                description_es=describe_es(
                    zone, damage_type, pending=not confirmed, side_doubt=cl.side_conf < SIDE_CONF_MIN
                ),
                severity=_cluster_severity(cl),
                confidence=a.score,
                status=DamageStatus.CONFIRMED if confirmed else DamageStatus.PENDING_VERIFICATION,
                seen=ranges,
                seen_whole_video=is_whole_video(ranges, duration_s),
                evidence=evidence,
                diagram=diagram_point(zone),
                flags=_flags(a, conds, capped=verification_capped),
            )
        )
    return items


# --------------------------------------------------------------------------------------------------------
# Clean / unseen zones
# --------------------------------------------------------------------------------------------------------


def _borders_a_candidate(zone: CarZone, seen_zones: Iterable[tuple[CarPart, Side | None]]) -> bool:
    """True if a candidate sits on a neighbour part (compatible side) or on the adjacent third of the same bumper."""
    for part, side in seen_zones:
        if part in PART_NEIGHBOURS[zone.part] and sides_compatible(side, zone.side):
            return True
        if part is zone.part and part in CENTRE_SIDED_PARTS and (side, zone.side) in _BUMPER_THIRDS_ADJACENT:
            return True
    return False


def clean_and_unseen_zones(
    visibility: Visibility, clusters: Iterable[Cluster]
) -> tuple[list[CarZone], list[CarZone]]:
    """Canonical zones split into (clean, unseen); zones with any cluster (even dropped) are neither.

    ``unseen``: fewer than MIN_SHARP_FRAMES_FOR_CLEAN sharp visible frames, or a part we cannot judge from a
    walk-around (``NEVER_CLEAN_PARTS``), or bordering a candidate's zone (``_borders_a_candidate``).
    ``clean``: seen well, no candidate on it or next to it.
    Pass ALL clusters (dropped included): a dropped doubt still means "not clean".
    """
    cls = list(clusters)
    # a cluster absorbed by a V2/V3 merge still marks the (part, side) of every candidate it contained
    seen_zones = {(c.part, c.side) for cl in cls for c in cl.candidates} | {(cl.part, cl.side) for cl in cls}
    clean: list[CarZone] = []
    unseen: list[CarZone] = []
    for zone in CANONICAL_ZONES:
        if any(part is zone.part and sides_compatible(side, zone.side) for part, side in seen_zones):
            continue
        if zone.part in NEVER_CLEAN_PARTS or _borders_a_candidate(zone, seen_zones):
            unseen.append(zone)
            continue
        samples = _visible_samples(visibility, zone.part, zone.side)
        sharp = sum(1 for q in samples.values() if q >= SHARP_MIN_REL)
        (clean if sharp >= MIN_SHARP_FRAMES_FOR_CLEAN else unseen).append(zone)
    return clean, unseen
