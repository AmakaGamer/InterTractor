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
from dataclasses import dataclass, field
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
    DamageFamily,
    damage_family,
    diagram_point,
    sides_compatible,
    zone_label_es,
)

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

    @property
    def ref(self) -> str:
        """Stable key used by ``Verification.ref``."""
        side = self.side.value if self.side is not None else "none"
        return f"{self.part.value}:{side}:{self.family.value}"

    @property
    def n_frames(self) -> int:
        return len({c.frame_index for c in self.candidates})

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
    (headlight, taillight, mirror) with the same family merge into one ``Side.BOTH`` cluster.
    """
    groups: dict[tuple[CarPart, DamageFamily], dict[Side | None, list[Candidate]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for cand in candidates:
        groups[(cand.part, damage_family(cand.damage_type))][cand.side].append(cand)

    clusters: list[Cluster] = []
    for (part, family), by_side in groups.items():
        sided = [s for s in by_side if s is not None]
        if None in by_side and len(sided) == 1:
            by_side[sided[0]].extend(by_side.pop(None))
        if part in SYMMETRIC_PARTS and Side.LEFT in by_side and Side.RIGHT in by_side:
            left, right = by_side.pop(Side.LEFT), by_side.pop(Side.RIGHT)
            both = [*left, *right, *by_side.pop(Side.BOTH, [])]
            side_conf = min(_mean_side_conf(left), _mean_side_conf(right))
            clusters.append(Cluster(part, Side.BOTH, family, tuple(sorted(both, key=_sort_key)), side_conf))
        for side, members in by_side.items():
            ordered = tuple(sorted(members, key=_sort_key))
            clusters.append(Cluster(part, side, family, ordered, _mean_side_conf(ordered)))
    clusters.sort(key=lambda c: (c.first_t_s, c.ref))
    return clusters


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
        and _verification_value(verification) > 0.0
        and cl.side_conf >= SIDE_CONF_MIN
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


def clean_and_unseen_zones(
    visibility: Visibility, clusters: Iterable[Cluster]
) -> tuple[list[CarZone], list[CarZone]]:
    """Canonical zones split into (clean, unseen); zones with any cluster (even dropped) are neither.

    ``unseen``: fewer than MIN_SHARP_FRAMES_FOR_CLEAN sharp visible frames. ``clean``: seen well, no candidate.
    Pass ALL clusters (dropped included): a dropped doubt still means "not clean".
    """
    cls = list(clusters)
    clean: list[CarZone] = []
    unseen: list[CarZone] = []
    for zone in CANONICAL_ZONES:
        if any(c.part is zone.part and sides_compatible(c.side, zone.side) for c in cls):
            continue
        samples = _visible_samples(visibility, zone.part, zone.side)
        sharp = sum(1 for q in samples.values() if q >= SHARP_MIN_REL)
        (clean if sharp >= MIN_SHARP_FRAMES_FOR_CLEAN else unseen).append(zone)
    return clean, unseen
