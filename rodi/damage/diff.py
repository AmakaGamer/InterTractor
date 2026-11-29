"""L5 extra: check-in vs check-out comparison of two ``WalkaroundResult``s -> ``WalkaroundDiff``.

Pure and deterministic (no I/O, no model calls). A check-out damage can match one check-in damage when their
zones are compatible (same or adjacent part, compatible side) and their damage families are equal or related.
Within one part and side the diagram distance refines the score. The assignment maximises the number of
matches, then the total similarity: every wrong "new" claim is worse for the workshop than a missed one.

Honesty rules (robustness-uncertainty.md), reported in ``meta.extra`` so the UI can hedge:
- either walk-around unusable -> ``comparable=False`` and empty lists (never "everything is new");
- check-out items the receptionist rejected are ignored; check-in items they rejected still absorb a
  re-detection (``matched_to_rejected_at_check_in``) instead of it becoming "new";
- a new damage whose zone was not positively seen clean at check-in, and a vanished one whose zone was not
  seen clean at check-out, are named (``*_not_confirmed_clean_*``): listed, but not asserted;
- new items still ``pending_verification`` and near-tie matches (``ambiguous_matches``) are named too.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from rodi.contracts import (
    CarZone,
    DamageItem,
    DamageMatch,
    DamageStatus,
    DiagramPoint,
    Meta,
    ReviewDecision,
    Side,
    Status,
    WalkaroundDiff,
    WalkaroundResult,
)
from rodi.damage.zones import (
    CANONICAL_ZONES,
    DamageFamily,
    damage_family,
    diagram_point,
    parts_compatible,
    sides_compatible,
)

METHOD: Final = "walkaround_diff_v1"

# All weights below are guesses (no check-in/check-out pairs in the RODI dataset); revisit with real pairs.
MIN_MATCH_SIMILARITY: Final = 0.45  # below: different damages. 0.40 -> 0.45 (D-037): a neighbour-part + related-type pair (0.42) no longer absorbs a new damage
NEIGHBOUR_PART_FACTOR: Final = 0.70  # damage put on an adjacent panel by the detector (plan s.4 match rule)
UNCERTAIN_SIDE_FACTOR: Final = 0.85  # one side unknown, or BOTH vs left/right
RELATED_FAMILY_FACTOR: Final = 0.60  # e.g. scratch vs chip: the model often confuses small surface damage
DIAGRAM_SCALE: Final = 0.25  # pin distance (diagram units) at which the factor drops to 1/e
AMBIGUITY_MARGIN: Final = 0.05  # an alternative pair this close to the chosen one makes the match ambiguous
MAX_EXACT_OUT_ITEMS: Final = 12  # exact search is O(items x 2^out) per group; bigger groups use greedy
_COMPARABLE: Final = frozenset({Status.OK, Status.LOW_CONFIDENCE})

# Families a detector can plausibly confuse for the same defect (guess; no paired data to calibrate on).
_RELATED_FAMILIES: Final[frozenset[frozenset[DamageFamily]]] = frozenset(
    {
        frozenset({DamageFamily.SURFACE, DamageFamily.CHIP}),
        frozenset({DamageFamily.SURFACE, DamageFamily.PAINT}),
        frozenset({DamageFamily.SURFACE, DamageFamily.DEFORMATION}),
        frozenset({DamageFamily.OTHER, DamageFamily.SURFACE}),
        frozenset({DamageFamily.OTHER, DamageFamily.CHIP}),
        frozenset({DamageFamily.OTHER, DamageFamily.DEFORMATION}),
        frozenset({DamageFamily.OTHER, DamageFamily.PAINT}),
    }
)

Extra = dict[str, str | int | float | bool | None]


@dataclass(frozen=True)
class _Pair:
    similarity: float
    check_in: DamageItem
    check_out: DamageItem


def compare_walkarounds(check_in: WalkaroundResult, check_out: WalkaroundResult) -> WalkaroundDiff:
    """Diff two walk-arounds of the same vehicle. Never raises on valid models; unusable input -> not comparable."""
    reason = _not_comparable_reason(check_in, check_out)
    if reason is not None:
        meta = Meta(method=METHOD, extra={"comparable": False, "reason": reason})
        return _diff(check_in, check_out, meta=meta)
    after = [d for d in check_out.damages if d.review is not ReviewDecision.REJECTED]
    pairs = _candidate_pairs(check_in.damages, after)
    chosen = _assign(pairs)
    matched_out = {p.check_out.damage_id for p in chosen}
    matched_in = {p.check_in.damage_id for p in chosen}
    new = [d for d in after if d.damage_id not in matched_out]
    active_in = [d for d in check_in.damages if d.review is not ReviewDecision.REJECTED]
    gone = [d for d in active_in if d.damage_id not in matched_in]
    extra = _extra(check_in, check_out, chosen, pairs, new, gone, n_in=len(active_in), n_out=len(after))
    return _diff(
        check_in,
        check_out,
        meta=Meta(method=METHOD, extra=extra),
        matched=[_to_match(p) for p in chosen],
        new_ids=[d.damage_id for d in new],
        not_seen_ids=[d.damage_id for d in gone],
    )


def damage_similarity(a: DamageItem, b: DamageItem) -> float:
    """Similarity in [0, 1] of two damages as the same physical defect (0 = incompatible zone or type)."""
    zone = _zone_factor(a.zone, b.zone)
    family = _family_factor(a, b)
    if zone == 0.0 or family == 0.0:
        return 0.0
    return zone * family * _diagram_factor(a, b)


# ------------------------------------------------------------------------------------------ assignment


def _candidate_pairs(before: Sequence[DamageItem], after: Sequence[DamageItem]) -> list[_Pair]:
    pairs = [
        _Pair(sim, b, a)
        for b in before
        for a in after
        if (sim := damage_similarity(b, a)) >= MIN_MATCH_SIMILARITY
    ]
    return sorted(pairs, key=lambda p: (-p.similarity, p.check_in.number, p.check_out.number))


def _assign(pairs: Sequence[_Pair]) -> list[_Pair]:
    """One-to-one pairs maximising (number of matches, total similarity) per connected group of candidates.

    A group with more than ``MAX_EXACT_OUT_ITEMS`` check-out items uses greedy (bounded time, deterministic).
    """
    chosen: list[_Pair] = []
    for group in _groups(pairs):
        n_out = len({p.check_out.damage_id for p in group})
        chosen += _greedy(group) if n_out > MAX_EXACT_OUT_ITEMS else _exact(group)
    return sorted(chosen, key=lambda p: (p.check_out.damage_id, p.check_in.damage_id))


def _groups(pairs: Sequence[_Pair]) -> list[list[_Pair]]:
    """Connected components of the check-in/check-out candidate graph (order of ``pairs`` kept)."""
    parent: dict[str, str] = {}

    def root(x: str) -> str:
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x

    for p in pairs:
        a, b = root("i" + p.check_in.damage_id), root("o" + p.check_out.damage_id)
        if a != b:
            parent[max(a, b)] = min(a, b)
    groups: dict[str, list[_Pair]] = {}
    for p in pairs:
        groups.setdefault(root("i" + p.check_in.damage_id), []).append(p)
    return [groups[k] for k in sorted(groups)]


def _greedy(pairs: Sequence[_Pair]) -> list[_Pair]:
    used: set[str] = set()
    chosen: list[_Pair] = []
    for p in pairs:  # already sorted by descending similarity, stable tie-breaks
        keys = {"i" + p.check_in.damage_id, "o" + p.check_out.damage_id}
        if not keys & used:
            used |= keys
            chosen.append(p)
    return chosen


def _exact(pairs: Sequence[_Pair]) -> list[_Pair]:
    """Depth-first search over check-in items with memo on (item index, used check-out ids)."""
    in_ids = sorted({p.check_in.damage_id for p in pairs})
    options = {i: [p for p in pairs if p.check_in.damage_id == i] for i in in_ids}
    memo: dict[tuple[int, frozenset[str]], tuple[int, float, tuple[_Pair, ...]]] = {}

    def best(k: int, used: frozenset[str]) -> tuple[int, float, tuple[_Pair, ...]]:
        if k == len(in_ids):
            return 0, 0.0, ()
        key = (k, used)
        if key not in memo:
            result = best(k + 1, used)  # leave this check-in item unmatched
            for p in options[in_ids[k]]:
                if p.check_out.damage_id in used:
                    continue
                n, total, rest = best(k + 1, used | {p.check_out.damage_id})
                candidate = (n + 1, total + p.similarity, (p, *rest))
                if (candidate[0], round(candidate[1], 9)) > (result[0], round(result[1], 9)):
                    result = candidate
            memo[key] = result
        return memo[key]

    return list(best(0, frozenset())[2])


def _to_match(pair: _Pair) -> DamageMatch:
    evidence = math.sqrt(pair.check_in.confidence * pair.check_out.confidence)
    return DamageMatch(
        check_in_id=pair.check_in.damage_id,
        check_out_id=pair.check_out.damage_id,
        confidence=round(pair.similarity * evidence, 4),
    )


def _ambiguous(chosen: Sequence[_Pair], pairs: Sequence[_Pair]) -> list[DamageItem]:
    """Check-out items whose match has a rival pair (same check-in or check-out item) almost as similar."""
    out: list[DamageItem] = []
    for c in chosen:
        rivals = (
            p
            for p in pairs
            if p is not c
            and (p.check_in is c.check_in or p.check_out is c.check_out)
            and p.similarity >= c.similarity - AMBIGUITY_MARGIN
        )
        if any(True for _ in rivals):
            out.append(c.check_out)
    return out


# ----------------------------------------------------------------------------------------- similarity


def _zone_factor(a: CarZone, b: CarZone) -> float:
    if not parts_compatible(a.part, b.part) or not sides_compatible(a.side, b.side):
        return 0.0
    part = 1.0 if a.part is b.part else NEIGHBOUR_PART_FACTOR
    side = 1.0 if a.side is b.side else UNCERTAIN_SIDE_FACTOR
    return part * side


def _family_factor(a: DamageItem, b: DamageItem) -> float:
    fa, fb = damage_family(a.damage_type), damage_family(b.damage_type)
    if fa is fb:
        return 1.0
    return RELATED_FAMILY_FACTOR if frozenset({fa, fb}) in _RELATED_FAMILIES else 0.0


def _diagram_factor(a: DamageItem, b: DamageItem) -> float:
    """Pin distance, only for the same part and side (it separates e.g. a corner from the panel middle).

    Across parts or sides the pins differ by construction (BOTH uses the left pin, no side the centre pin),
    which the zone factor already prices in.
    """
    if a.zone.part is not b.zone.part or a.zone.side is not b.zone.side:
        return 1.0
    pa, pb = _pin(a), _pin(b)
    if pa is None or pb is None:
        return 1.0
    return math.exp(-math.dist((pa.x, pa.y), (pb.x, pb.y)) / DIAGRAM_SCALE)


def _pin(item: DamageItem) -> DiagramPoint | None:
    return item.diagram or diagram_point(item.zone)


# --------------------------------------------------------------------------------------------- honesty


def _not_comparable_reason(check_in: WalkaroundResult, check_out: WalkaroundResult) -> str | None:
    for label, result in (("check-in", check_in), ("check-out", check_out)):
        if result.status not in _COMPARABLE:
            detail = f": {result.reason}" if result.reason else ""
            return f"{label} sin resultado utilizable ({result.status.value}){detail}"
    return None


def confirmed_clean(zone: CarZone, clean_zones: Iterable[CarZone]) -> bool:
    """True only if every side the zone could be on was listed clean (unknown side -> all canonical sides)."""
    canonical = {c.side for c in CANONICAL_ZONES if c.part is zone.part}
    if zone.side is None:
        required = canonical
    elif zone.side is Side.BOTH:
        required = {Side.LEFT, Side.RIGHT}
    elif zone.side is Side.CENTRE and canonical == {None}:
        required = {None}  # centre-line part (bonnet, roof...): canonical zone has no side
    else:
        required = {zone.side}
    clean_sides = {c.side for c in clean_zones if c.part is zone.part}
    return bool(required) and required <= clean_sides


def _extra(
    check_in: WalkaroundResult,
    check_out: WalkaroundResult,
    chosen: Sequence[_Pair],
    pairs: Sequence[_Pair],
    new: Sequence[DamageItem],
    gone: Sequence[DamageItem],
    *,
    n_in: int,
    n_out: int,
) -> Extra:
    extra: Extra = {
        "comparable": True,
        "n_check_in": n_in,
        "n_check_out": n_out,
        "new_in_zone_not_confirmed_clean_at_check_in": _ids(
            d for d in new if not confirmed_clean(d.zone, check_in.clean_zones)
        ),
        "not_seen_in_zone_not_confirmed_clean_at_check_out": _ids(
            d for d in gone if not confirmed_clean(d.zone, check_out.clean_zones)
        ),
        "new_pending_verification": _ids(d for d in new if d.status is DamageStatus.PENDING_VERIFICATION),
        "matched_to_rejected_at_check_in": _ids(
            p.check_out for p in chosen if p.check_in.review is ReviewDecision.REJECTED
        ),
        "ambiguous_matches": _ids(_ambiguous(chosen, pairs)),
    }
    if Status.LOW_CONFIDENCE in (check_in.status, check_out.status):
        extra["reason"] = "al menos una inspección tiene baja confianza: revisar el resultado"
    return extra


def _ids(items: Iterable[DamageItem]) -> str:
    return ",".join(sorted({d.damage_id for d in items}))


def _diff(
    check_in: WalkaroundResult,
    check_out: WalkaroundResult,
    *,
    meta: Meta,
    matched: Sequence[DamageMatch] = (),
    new_ids: Sequence[str] = (),
    not_seen_ids: Sequence[str] = (),
) -> WalkaroundDiff:
    return WalkaroundDiff(
        check_in_element_id=check_in.element_id,
        check_out_element_id=check_out.element_id,
        matched=list(matched),
        new_damage_ids=sorted(new_ids),
        not_seen_damage_ids=sorted(not_seen_ids),
        meta=meta,
    )
