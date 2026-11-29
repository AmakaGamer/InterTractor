"""L5 (360° walk-around) eval: our predicted damage list vs the RODI ground truth built by ``eval/l5_gt.py``.

Usage (repo root, venv active)::

    python eval/l5_gt.py                                        # once: build the ground truth
    python eval/l5_eval.py --pred-dir outputs/l5 --split all    # score saved <car>.json results (CLI layout)
    python eval/l5_eval.py --run --pred-dir outputs/l5_eval     # analyse the videos, save preds there, score
    python eval/l5_eval.py --run --cache-only --split heldout   # replay from the LLM disk cache, never the network
    python eval/l5_eval.py --run --provider fake                # pipeline smoke test, no cost
    python eval/l5_eval.py --pred-dir DIR --errors --out docs/experiments/l5.md

An eval, not a unit test: it measures and logs, it asserts nothing about the score. It prints counts, rates and
zone labels only (no plates, no images, no RODI text). Exit codes: 0 ok (also when the dataset is absent),
2 bad input / nothing to score.

Match rule (plan A-l5 section 4): a prediction matches a GT row when zone (same part or neighbouring part, see
``PART_NEIGHBOURS``), side (compatible) and time (prediction ranges widened by ``TIME_TOL_S`` overlap a GT range)
agree. Damage type is not a match condition (family agreement is reported). Assignment is one-to-one maximum
bipartite matching (Kuhn augmenting paths, deterministic order).
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import sys
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
for _path in (
    REPO_ROOT,
    Path(__file__).resolve().parent,
):  # `python eval/l5_eval.py` puts only eval/ on sys.path
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import l5_gt  # noqa: E402

from rodi.contracts import (  # noqa: E402
    CarZone,
    DamageItem,
    DamageStatus,
    InspectionKind,
    Status,
    WalkaroundResult,
)
from rodi.damage.zones import damage_family, parts_compatible, sides_compatible  # noqa: E402
from rodi.errors import ExternalServiceError  # noqa: E402

logger = logging.getLogger("l5_eval")

# ------------------------------------------------------------------------------------------ constants

TIME_TOL_S = 2.0  # prediction time ranges are widened by this much each side; source: plan A-l5 s.4 (GT windows are 1-8 s)
HELDOUT_CARS = frozenset({"elisenda"})  # plan A-l5 s.4: white paint + reflections = FP stress, never tuned on
HIGH_CONFIDENCE_LABELS = "Alta + Media-alta"
RELIABILITY_EDGES: tuple[float, ...] = (
    0.0,
    0.3,
    0.5,
    0.7,
    0.85,
    1.0,
)  # bucket lower edges, last inclusive; guess
WHOLE_VIDEO_END_S = 1.0e6  # stand-in end time for "seen the whole video"
CALLS_KEY = "llm_calls"  # meta.extra key an engine reports its VLM call count under
SPLITS = ("all", "tune", "heldout")
VARIANTS = ("primary", "strict", "side_agnostic")
DEFAULT_RUN_DIR = REPO_ROOT / "outputs" / "l5_eval"


class EvalInputError(ValueError):
    """Bad input to the eval (missing ground truth, unreadable prediction, unknown car)."""


class CacheMissError(ExternalServiceError):
    """Raised in ``--cache-only`` mode when the LLM disk cache has no entry (the network is never called).

    An ``ExternalServiceError`` (not ``ProviderUnavailableError``) so ``FallbackVisionClient`` tries the cached
    fallback provider and the engine degrades like it does on a real failed call.
    """


# ------------------------------------------------------------------------------------------ data model


@dataclass(frozen=True)
class GtItem:
    car: str
    number: int
    zones: tuple[CarZone, ...]
    families: frozenset[str]
    high: bool
    seen_s: tuple[tuple[float, float], ...]
    whole_video: bool

    @property
    def label(self) -> str:
        return " | ".join(zone_label(z) for z in self.zones) or "?"


def zone_label(zone: CarZone) -> str:
    return f"{zone.part.value}/{zone.side.value if zone.side else '-'}"


def gt_items_for(car: str, car_data: Mapping[str, Any]) -> list[GtItem]:
    """GT rows of one car, ordered by row number."""
    items = []
    for row in car_data["items"]:
        items.append(
            GtItem(
                car=car,
                number=int(row["number"]),
                zones=tuple(CarZone.model_validate(z) for z in row["zones"]),
                families=frozenset(row.get("families", [])),
                high=bool(row["high"]),
                seen_s=tuple((float(r["start_s"]), float(r["end_s"])) for r in row["seen"]),
                whole_video=bool(row["seen_whole_video"]),
            )
        )
    return sorted(items, key=lambda g: g.number)


def pred_ranges_s(item: DamageItem) -> list[tuple[float, float]]:
    """Time ranges of a predicted item; falls back to its evidence timestamps (points) when ``seen`` is empty."""
    if item.seen_whole_video:
        return [(0.0, WHOLE_VIDEO_END_S)]
    if item.seen:
        return [(r.start_s, r.end_s) for r in item.seen]
    return [(e.timestamp_s, e.timestamp_s) for e in item.evidence]


# ------------------------------------------------------------------------------------------ matching


def _zones_match(pred: CarZone, gt: CarZone, *, strict: bool, side_agnostic: bool) -> bool:
    part_ok = pred.part is gt.part if strict else parts_compatible(pred.part, gt.part)
    return part_ok and (side_agnostic or sides_compatible(pred.side, gt.side))


def time_overlap_s(pred: DamageItem, gt: GtItem) -> float | None:
    """Best overlap (s) between a tolerance-widened prediction range and a GT range; None when disjoint."""
    gt_ranges = [(0.0, WHOLE_VIDEO_END_S)] if gt.whole_video else list(gt.seen_s)
    best: float | None = None
    for p_start, p_end in pred_ranges_s(pred):
        for g_start, g_end in gt_ranges:
            overlap = min(p_end + TIME_TOL_S, g_end) - max(p_start - TIME_TOL_S, g_start)
            if overlap >= 0.0 and (best is None or overlap > best):
                best = overlap
    return best


def edge_key(pred: DamageItem, gt: GtItem, *, strict: bool, side_agnostic: bool) -> tuple[float, int] | None:
    """Tie-break key (time overlap, family agreement) when pred and GT match, else None."""
    if not any(_zones_match(pred.zone, z, strict=strict, side_agnostic=side_agnostic) for z in gt.zones):
        return None
    overlap = time_overlap_s(pred, gt)
    if overlap is None:
        return None
    family_ok = int(damage_family(pred.damage_type).value in gt.families)
    return (min(overlap, 1.0e3), family_ok)


def assign(
    gts: Sequence[GtItem], preds: Sequence[DamageItem], *, strict: bool = False, side_agnostic: bool = False
) -> tuple[dict[int, int], dict[int, list[int]]]:
    """One-to-one maximum matching. Returns (gt index -> pred index, gt index -> all matching pred indices).

    Kuhn augmenting paths, GTs visited by row number, each GT's candidates ordered by (time overlap desc, family
    agreement desc, pred number): deterministic, and optimal in cardinality where greedy would not be.
    """
    order = sorted(range(len(gts)), key=lambda i: gts[i].number)
    adjacency: dict[int, list[int]] = {}
    for gi in order:
        scored = []
        for pi, pred in enumerate(preds):
            key = edge_key(pred, gts[gi], strict=strict, side_agnostic=side_agnostic)
            if key is not None:
                scored.append((-key[0], -key[1], pred.number, pi))
        adjacency[gi] = [pi for *_, pi in sorted(scored)]
    owner: dict[int, int] = {}  # pred index -> gt index

    def augment(gi: int, seen: set[int]) -> bool:
        for pi in adjacency[gi]:
            if pi in seen:
                continue
            seen.add(pi)
            if pi not in owner or augment(owner[pi], seen):
                owner[pi] = gi
                return True
        return False

    for gi in order:
        augment(gi, set())
    return {gi: pi for pi, gi in owner.items()}, adjacency


# ------------------------------------------------------------------------------------------ scoring


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, other: Counts) -> None:
        self.tp += other.tp
        self.fp += other.fp
        self.fn += other.fn

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None

    @property
    def f1(self) -> float:
        """0.0 when nothing matched (also when both sides are empty: no evidence of skill)."""
        denom = 2 * self.tp + self.fp + self.fn
        return 2 * self.tp / denom if denom else 0.0


@dataclass
class CarScore:
    car: str
    n_gt: int
    n_pred: int
    status: str
    counts: dict[str, Counts] = field(default_factory=dict)  # by VARIANTS
    high: Counts = field(default_factory=Counts)  # tp/fn of high-confidence GT rows
    covered: int = 0  # GT rows touched by any prediction (many-to-one)
    confirmed_tp: int = 0
    confirmed_n: int = 0
    family_ok: int = 0
    family_n: int = 0
    clean_contradictions: int = 0
    calls: float | None = None
    reliability: list[tuple[float, bool]] = field(default_factory=list)  # (pred confidence, matched)
    false_pos: list[DamageItem] = field(default_factory=list)
    false_neg: list[GtItem] = field(default_factory=list)


def _clean_contradictions(gts: Sequence[GtItem], clean: Sequence[CarZone]) -> int:
    """GT rows whose zone (exact part, compatible side) is declared clean by the prediction."""
    return sum(
        any(c.part is z.part and sides_compatible(c.side, z.side) for c in clean for z in g.zones)
        for g in gts
    )


def _calls(result: WalkaroundResult) -> float | None:
    value = result.meta.extra.get(CALLS_KEY) if result.meta is not None else None
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def score_car(car: str, gts: Sequence[GtItem], result: WalkaroundResult) -> CarScore:
    preds = list(result.damages)
    score = CarScore(
        car=car, n_gt=len(gts), n_pred=len(preds), status=result.status.value, calls=_calls(result)
    )
    for variant in VARIANTS:
        pairs, adjacency = assign(
            gts, preds, strict=variant == "strict", side_agnostic=variant == "side_agnostic"
        )
        tp = len(pairs)
        score.counts[variant] = Counts(tp=tp, fp=len(preds) - tp, fn=len(gts) - tp)
        if variant != "primary":
            continue
        matched_preds = set(pairs.values())
        score.covered = sum(bool(adjacency[gi]) for gi in range(len(gts)))
        score.high = Counts(
            tp=sum(gts[gi].high for gi in pairs),
            fn=sum(gts[gi].high for gi in range(len(gts)) if gi not in pairs),
        )
        for pi, pred in enumerate(preds):
            score.reliability.append((pred.confidence, pi in matched_preds))
            if pred.status is DamageStatus.CONFIRMED:
                score.confirmed_n += 1
                score.confirmed_tp += pi in matched_preds
            if pi not in matched_preds:
                score.false_pos.append(pred)
        score.false_neg = [gts[gi] for gi in range(len(gts)) if gi not in pairs]
        for gi, pi in pairs.items():
            if gts[gi].families:
                score.family_n += 1
                score.family_ok += damage_family(preds[pi].damage_type).value in gts[gi].families
    score.clean_contradictions = _clean_contradictions(gts, result.clean_zones)
    return score


def _ratio(num: float, den: float) -> float | None:
    return num / den if den else None


def reliability_table(scores: Sequence[CarScore]) -> list[dict[str, Any]]:
    """Per confidence bucket: number of predictions and the share that matched (precision)."""
    rows = []
    edges = RELIABILITY_EDGES
    for lo, hi in pairwise(edges):
        last = hi == edges[-1]
        picked = [m for s in scores for c, m in s.reliability if lo <= c < hi or (last and c == hi)]
        rows.append(
            {"bucket": f"{lo:.2f}-{hi:.2f}", "n": len(picked), "precision": _ratio(sum(picked), len(picked))}
        )
    return rows


def summarize(scores: Sequence[CarScore]) -> dict[str, Any]:
    """Micro/macro metrics over the given cars. Undefined ratios are None, never 0."""
    total = {v: Counts() for v in VARIANTS}
    for s in scores:
        for v in VARIANTS:
            total[v].add(s.counts[v])
    high = Counts()
    for s in scores:
        high.add(s.high)
    n_gt = sum(s.n_gt for s in scores)
    calls = [s.calls for s in scores if s.calls is not None]
    primary = total["primary"]
    return {
        "cars": [s.car for s in scores],
        "n_gt": n_gt,
        "n_pred": sum(s.n_pred for s in scores),
        "tp": primary.tp,
        "fp": primary.fp,
        "fn": primary.fn,
        "precision": primary.precision,
        "recall": primary.recall,
        "f1_micro": primary.f1,
        "f1_macro": sum(s.counts["primary"].f1 for s in scores) / len(scores) if scores else None,
        "f1_strict_part": total["strict"].f1,
        "f1_side_agnostic": total["side_agnostic"].f1,
        "recall_high_gt": high.recall,
        "precision_confirmed": _ratio(
            sum(s.confirmed_tp for s in scores), sum(s.confirmed_n for s in scores)
        ),
        "recall_covered": _ratio(sum(s.covered for s in scores), n_gt),
        "family_accuracy": _ratio(sum(s.family_ok for s in scores), sum(s.family_n for s in scores)),
        "clean_contradictions": sum(s.clean_contradictions for s in scores),
        "calls_per_video": sum(calls) / len(calls) if calls else None,
        "failed_cars": [s.car for s in scores if s.status in (Status.UNMEASURABLE.value, Status.ERROR.value)],
        "per_car": {
            s.car: {
                "tp": s.counts["primary"].tp,
                "fp": s.counts["primary"].fp,
                "fn": s.counts["primary"].fn,
                "precision": s.counts["primary"].precision,
                "recall": s.counts["primary"].recall,
                "f1": s.counts["primary"].f1,
            }
            for s in scores
        },
        "reliability": reliability_table(scores),
    }


# ------------------------------------------------------------------------------------------ loading


def select_cars(gt: Mapping[str, Any], split: str, only: Collection[str] = ()) -> list[str]:
    """Cars of a split, optionally restricted to ``only``; an unknown or out-of-split name is an error."""
    cars = sorted(gt["cars"])
    if split == "tune":
        cars = [c for c in cars if c not in HELDOUT_CARS]
    elif split == "heldout":
        cars = [c for c in cars if c in HELDOUT_CARS]
    unknown = sorted(set(only) - set(cars))
    if unknown:
        raise EvalInputError(f"car(s) not in split {split!r}: {', '.join(unknown)}")
    return [c for c in cars if not only or c in only]


def load_result(path: Path) -> WalkaroundResult:
    try:
        return WalkaroundResult.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # pydantic ValidationError is a ValueError
        raise EvalInputError(f"{path.name}: unreadable prediction ({type(exc).__name__})") from None


def score_pred_dir(
    gt: Mapping[str, Any], cars: Sequence[str], pred_dir: Path
) -> tuple[list[CarScore], list[str]]:
    """Score ``<car>.json`` files; returns (scores, cars without a prediction file)."""
    scores, missing = [], []
    for car in cars:
        path = pred_dir / f"{car}.json"
        if not path.is_file():
            missing.append(car)
            continue
        scores.append(score_car(car, gt_items_for(car, gt["cars"][car]), load_result(path)))
    return scores, missing


# ------------------------------------------------------------------------------------------ running


@contextlib.contextmanager
def cache_only_mode(allow_miss: Collection[str] = (), max_live: int | None = None) -> Iterator[Counter[str]]:
    """Make every real-provider cache miss raise ``CacheMissError`` instead of calling the network.

    Patches, for the duration of the block (``rodi/llm.py`` is untouched, everything restored in ``finally``):
    ``CachedVisionClient._call_validated`` (reached only after a cache miss) raises; the fallback client's
    circuit breaker is disabled so replay does not depend on call order; ``FallbackVisionClient.generate_structured``
    is wrapped to count calls where both providers missed. Yields a counter: ``misses`` (any provider cache miss,
    including ones the fallback then answered), ``unanswered`` (every provider failed; only counted when a
    fallback client was used, see ``fallback_client_calls``).

    ``allow_miss``: schema class names (e.g. ``ConditionRead``) whose cache misses ARE sent live (the spend guard of
    plan E3b: at most one live call per video, every other schema must hit the cache). ``stats["live"]`` counts them.
    ``max_live``: spend cap; the call after the ``max_live``-th live one raises ``CacheMissError`` (counted in
    ``misses``), so a run can never bill more than N calls (plan E5).
    """
    from rodi.llm import CachedVisionClient, FallbackVisionClient

    original_call = CachedVisionClient._call_validated
    original_record = FallbackVisionClient._record_primary_failure
    original_generate = FallbackVisionClient.generate_structured
    stats: Counter[str] = Counter()

    allowed = frozenset(allow_miss)

    def refuse(self: Any, prompt: str, images: Any, schema: Any, *args: Any, **kwargs: Any) -> Any:
        if getattr(schema, "__name__", None) in allowed and (max_live is None or stats["live"] < max_live):
            stats["live"] += 1
            return original_call(self, prompt, images, schema, *args, **kwargs)
        stats["misses"] += 1
        raise CacheMissError("LLM cache miss in --cache-only mode")

    def no_breaker(*_args: Any, **_kwargs: Any) -> None:
        return None

    def counting_generate(self: Any, *args: Any, **kwargs: Any) -> Any:
        stats["fallback_client_calls"] += 1
        try:
            return original_generate(self, *args, **kwargs)
        except ExternalServiceError:
            stats["unanswered"] += 1
            raise

    CachedVisionClient._call_validated = refuse  # type: ignore[method-assign]
    FallbackVisionClient._record_primary_failure = no_breaker  # type: ignore[method-assign]
    FallbackVisionClient.generate_structured = counting_generate  # type: ignore[method-assign]
    try:
        yield stats
    finally:
        CachedVisionClient._call_validated = original_call  # type: ignore[method-assign]
        FallbackVisionClient._record_primary_failure = original_record  # type: ignore[method-assign]
        FallbackVisionClient.generate_structured = original_generate  # type: ignore[method-assign]


def use_fake_provider() -> None:
    """Select the fake VLM client for this process (no cost; the engine then runs on its fallbacks)."""
    from rodi.config import get_settings

    os.environ["RODI_VLM_PROVIDER"] = "fake"
    get_settings.cache_clear()


def run_engine(
    gt: Mapping[str, Any], cars: Sequence[str], dataset_dir: Path, out_dir: Path, analyse: Any | None = None
) -> list[str]:
    """Analyse each car's video (one failure never stops the rest), save ``<car>.json``; returns failed cars."""
    if analyse is None:
        from rodi.services import get_services

        services = get_services(use_mocks=False)
        if "analyse_walkaround" in services.mocked:
            raise EvalInputError("no real walk-around engine available (analyse_walkaround is still mocked)")
        analyse = services.analyse_walkaround
    out_dir.mkdir(parents=True, exist_ok=True)
    failed: list[str] = []
    for car in cars:
        video = dataset_dir / gt["cars"][car]["video"]
        try:
            result = analyse(video, element_id=car, kind=InspectionKind.CHECK_IN)
        except Exception as exc:  # per-element isolation: record and go on
            logger.exception("engine failed on %s", car)
            result = WalkaroundResult.failed(
                element_id=car, status=Status.ERROR, reason=f"{type(exc).__name__}", method="l5_eval"
            )
        if result.status in (Status.ERROR, Status.UNMEASURABLE):
            failed.append(car)
        (out_dir / f"{car}.json").write_text(result.model_dump_json() + "\n", encoding="utf-8")
    return failed


# ------------------------------------------------------------------------------------------ reporting


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def format_errors(scores: Sequence[CarScore]) -> str:
    """FP/FN lines: car, zone label, type, times, score. No plates, no images, no RODI text."""
    lines = []
    for s in scores:
        for p in s.false_pos:
            times = (
                "whole" if p.seen_whole_video else ",".join(f"{a:.0f}-{b:.0f}s" for a, b in pred_ranges_s(p))
            )
            lines.append(
                f"FP {s.car:9s} {zone_label(p.zone):26s} {p.damage_type.value:16s} {times:14s} "
                f"score={p.confidence:.2f} {p.status.value}"
            )
        for g in s.false_neg:
            times = "whole" if g.whole_video else ",".join(f"{a:.0f}-{b:.0f}s" for a, b in g.seen_s)
            lines.append(
                f"FN {s.car:9s} #{g.number:<2d} {g.label:24s} {','.join(sorted(g.families)) or '-':16s} {times:14s} "
                f"{'high' if g.high else 'low'}"
            )
    return "\n".join(lines)


def format_report(metrics: Mapping[str, Any]) -> str:
    lines = [
        f"cars: {', '.join(metrics['cars'])}  (GT {metrics['n_gt']}, predicted {metrics['n_pred']})",
        f"TP {metrics['tp']}  FP {metrics['fp']}  FN {metrics['fn']}",
        f"P {_pct(metrics['precision'])}  R {_pct(metrics['recall'])}  F1 micro {_pct(metrics['f1_micro'])}"
        f"  macro {_pct(metrics['f1_macro'])}",
        f"F1 strict-part {_pct(metrics['f1_strict_part'])}  side-agnostic {_pct(metrics['f1_side_agnostic'])}",
        f"recall on high GT ({HIGH_CONFIDENCE_LABELS}) {_pct(metrics['recall_high_gt'])}  "
        f"precision confirmed-only {_pct(metrics['precision_confirmed'])}  "
        f"covered recall {_pct(metrics['recall_covered'])}",
        f"family accuracy {_pct(metrics['family_accuracy'])}  clean-zone contradictions "
        f"{metrics['clean_contradictions']}  calls/video {_pct(metrics['calls_per_video'])}",
    ]
    for car, m in metrics["per_car"].items():
        lines.append(
            f"  {car:9s} TP {m['tp']} FP {m['fp']} FN {m['fn']}  P {_pct(m['precision'])} "
            f"R {_pct(m['recall'])} F1 {_pct(m['f1'])}"
        )
    if metrics["failed_cars"]:
        lines.append(f"failed/unmeasurable cars: {', '.join(metrics['failed_cars'])}")
    lines.append("score-bucket reliability (prediction confidence -> precision):")
    lines += [
        f"  {r['bucket']}  n={r['n']:<3d} precision {_pct(r['precision'])}" for r in metrics["reliability"]
    ]
    return "\n".join(lines)


def format_row(metrics: Mapping[str, Any], *, split: str, note: str, when: date, extra: str = "") -> str:
    """One `docs/experiments/l5.md` row (hypothesis and decision are left for the human to fill)."""
    after = (
        f"F1 {_pct(metrics['f1_micro'])} (P {_pct(metrics['precision'])} / R {_pct(metrics['recall'])}; "
        f"macro {_pct(metrics['f1_macro'])})"
    )
    secondary = (
        f"R high {_pct(metrics['recall_high_gt'])}; P confirmed {_pct(metrics['precision_confirmed'])}; "
        f"side-agnostic F1 {_pct(metrics['f1_side_agnostic'])}; calls/video {_pct(metrics['calls_per_video'])}"
        + (f"; {extra}" if extra else "")
    )
    change = f"split={split}; cars={len(metrics['cars'])}" + (f"; {note}" if note else "")
    return f"| {when.isoformat()} | l5-{split} | (fill) | {change} | {after} | {secondary} | (fill) |"


def append_markdown_row(out: Path, row: str) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    needs_newline = (
        out.exists() and out.stat().st_size > 0 and not out.read_text(encoding="utf-8").endswith("\n")
    )
    with out.open("a", encoding="utf-8") as handle:
        handle.write(("\n" if needs_newline else "") + row + "\n")


# ------------------------------------------------------------------------------------------ CLI


def _non_negative_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {raw!r}") from None
    if value < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return value


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="L5 walk-around eval against the RODI ground truth.")
    p.add_argument(
        "--pred-dir", type=Path, default=None, help="folder of <car>.json results (read; with --run: written)"
    )
    p.add_argument(
        "--run", action="store_true", help="analyse the videos with the registry engine, save to --pred-dir"
    )
    p.add_argument("--cache-only", action="store_true", help="with --run: LLM cache misses raise, no network")
    p.add_argument(
        "--allow-miss",
        action="append",
        default=[],
        choices=("ConditionRead", "DetectBatchRead"),  # spend guard: only these calls may go live
        metavar="SCHEMA",
        help="with --cache-only: cache misses of this schema (e.g. ConditionRead) are sent live; repeatable",
    )
    p.add_argument(
        "--max-live", type=_non_negative_int, default=None, help="with --allow-miss: cap on live calls"
    )
    p.add_argument(
        "--cars", default="", metavar="A,B", help="only these cars (must belong to --split; heldout needs it)"
    )
    p.add_argument("--provider", choices=("fake",), default=None, help="with --run: use the fake VLM client")
    p.add_argument("--split", choices=SPLITS, default="all")
    p.add_argument("--errors", action="store_true", help="list false positives / false negatives")
    p.add_argument("--out", type=Path, default=None, help="experiments log to append one markdown row to")
    p.add_argument("--note", default="")
    p.add_argument("--dataset-dir", type=Path, default=l5_gt.DEFAULT_DATASET_DIR)
    p.add_argument(
        "--gt", type=Path, default=None, help="ground_truth.json (default: built by eval/l5_gt.py)"
    )
    return p


def _split_summary_extra(scores: Sequence[CarScore]) -> str:
    tune = [s for s in scores if s.car not in HELDOUT_CARS]
    held = [s for s in scores if s.car in HELDOUT_CARS]
    if not tune or not held:
        return ""
    return f"tune F1 {_pct(summarize(tune)['f1_micro'])}; held-out F1 {_pct(summarize(held)['f1_micro'])}"


def main(argv: Sequence[str] | None = None, *, analyse: Callable[..., WalkaroundResult] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if not args.dataset_dir.is_dir():
        print(f"dataset folder not found: {args.dataset_dir} (nothing to evaluate)")
        return 0
    gt_path: Path = args.gt or l5_gt.find_file(args.dataset_dir, l5_gt.GT_FILENAME)
    try:
        if not gt_path.is_file():
            raise EvalInputError(f"ground truth not found: {gt_path.name} (run python eval/l5_gt.py first)")
        gt = l5_gt.load_ground_truth(gt_path)
        only = [c.strip() for c in args.cars.split(",") if c.strip()]
        cars = select_cars(gt, args.split, only)
        if not cars:
            raise EvalInputError("no cars in this split")
        pred_dir: Path | None = args.pred_dir
        if args.allow_miss and not (args.run and args.cache_only):
            raise EvalInputError("--allow-miss needs --run --cache-only")
        if args.max_live is not None and not args.allow_miss:
            raise EvalInputError("--max-live needs --allow-miss")
        if args.run:
            pred_dir = pred_dir or DEFAULT_RUN_DIR
            if args.provider == "fake":
                use_fake_provider()
            with (
                cache_only_mode(args.allow_miss, args.max_live)
                if args.cache_only
                else contextlib.nullcontext(Counter[str]()) as cache_stats
            ):
                failed = run_engine(gt, cars, args.dataset_dir, pred_dir, analyse)
            print(f"ran {len(cars)} videos -> {pred_dir} ({len(failed)} failed)")
            if args.cache_only:
                # without a fallback client every miss is unanswered (nobody else to ask)
                unanswered = (
                    cache_stats["unanswered"]
                    if cache_stats["fallback_client_calls"]
                    else cache_stats["misses"]
                )
                print(f"cache misses: {cache_stats['misses']} (unanswered by any provider: {unanswered})")
                if args.allow_miss:
                    print(f"live {cache_stats['live']} (calls allowed for {', '.join(args.allow_miss)})")
        if pred_dir is None:
            raise EvalInputError("give --pred-dir DIR (saved results) or --run")
        scores, missing = score_pred_dir(gt, cars, pred_dir)
        if not scores:
            raise EvalInputError("no prediction files found for this split")
    except (EvalInputError, l5_gt.GtError, KeyError, ValueError) as exc:
        print(f"cannot evaluate: {exc}", file=sys.stderr)
        return 2
    if missing:
        print(f"no prediction for: {', '.join(missing)} (not scored)")
    metrics = summarize(scores)
    print(format_report(metrics))
    if args.errors:
        print(format_errors(scores))
    if args.out is not None:
        extra = _split_summary_extra(scores) if args.split == "all" else ""
        append_markdown_row(
            args.out, format_row(metrics, split=args.split, note=args.note, when=date.today(), extra=extra)
        )
        print(f"appended row to {args.out}")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    raise SystemExit(main())
