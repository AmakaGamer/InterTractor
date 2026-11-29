"""Level-3 accuracy harness: score a TreadMeasurer on our labelled dataset.

Reads a labels CSV (one row per zone, schema in ``docs/capture-protocol.md``),
runs the measurer resolved by ``rodi.services`` on each tyre's photos and
reports MAE / bias / threshold-crossing rates against the depth-gauge truth.

Full-points target per the L3 rule: MAE <= 0.5 mm. Partial: MAE <= 1.0 mm.

Usage:
    python -m eval.l3_eval [--labels PATH] [--photos-root PATH] [--json]
"""

from __future__ import annotations

import argparse
import csv
import enum
import json
import logging
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from rodi.contracts import (
    ZONE_ORDER,
    Status,
    TreadZone,
    TyrePosition,
)
from rodi.services import get_services
from rodi.tread.measure import measure_tread as _measure_tread
from rodi.tread.types import CoinSpec, coin_spec_for_reference

logger = logging.getLogger(__name__)

# Correction-script targets (see .claude/rules/level-3-tread.md).
FULL_POINTS_MAE_MM = 0.5
PARTIAL_POINTS_MAE_MM = 1.0
WORST_CASES_SHOWN = 5


class DepthBucket(enum.Enum):
    """Traffic-light bands from the L3 spec (slide 8 of `data/Presentacio_Repte_RODI.pdf`).

    A ±0.5 mm error near 1.6 mm (legal boundary) changes the workshop verdict
    and can affect driver safety; the same error at 6 mm is cosmetic. Splitting
    MAE by bucket tells us where we are actually accurate -- and, since our
    current labelled set only covers ``CORRECT`` (4.4-5.5 mm), where our
    numbers are silent.
    """

    ILLEGAL = "illegal"  # < 1.6 mm (red)
    CHANGE = "change"  # 1.6-3 mm (orange)
    PLAN = "plan"  # 3-4 mm (yellow)
    CORRECT = "correct"  # >= 4 mm (green)


# Ordered top-of-range cut-points; the bucket is "the first band whose upper
# bound is above the depth". Matches the colour table in CLAUDE.md L3 section.
_BUCKET_UPPER_BOUNDS_MM: tuple[tuple[DepthBucket, float], ...] = (
    (DepthBucket.ILLEGAL, 1.6),
    (DepthBucket.CHANGE, 3.0),
    (DepthBucket.PLAN, 4.0),
)
_BUCKET_ORDER: tuple[DepthBucket, ...] = (
    DepthBucket.ILLEGAL,
    DepthBucket.CHANGE,
    DepthBucket.PLAN,
    DepthBucket.CORRECT,
)


def bucket_for(depth_mm: float) -> DepthBucket:
    """Classify a depth (mm) into one of the four traffic-light bands.

    Upper edges are exclusive; ``1.6`` lands in ``CHANGE`` (safe side on the
    legal boundary -- a tyre right at 1.6 mm is "change", not "illegal").
    """
    for bucket, upper in _BUCKET_UPPER_BOUNDS_MM:
        if depth_mm < upper:
            return bucket
    return DepthBucket.CORRECT


@dataclass(frozen=True)
class LabelRow:
    tyre_id: str
    position: TyrePosition | None
    zone: TreadZone
    depth_mm: float
    photo_files: tuple[str, ...]
    lighting: str
    phone: str
    reference: str
    notes: str


@dataclass(frozen=True)
class ZoneError:
    tyre_id: str
    zone: TreadZone
    ground_truth_mm: float
    predicted_mm: float | None
    status: Status
    abs_error_mm: float | None


@dataclass(frozen=True)
class EvalReport:
    method: str
    n_tyres: int
    n_zones: int
    n_unmeasurable: int
    mae_overall_mm: float | None
    mae_by_zone_mm: dict[TreadZone, float | None]
    bias_mm: float | None
    pct_within_full: float | None  # % zones with abs error <= FULL_POINTS_MAE_MM
    pct_within_partial: float | None
    worst_cases: tuple[ZoneError, ...]
    # Traffic-light split: per-bucket count + MAE (grouped by GROUND-TRUTH depth),
    # plus the share of zones whose predicted bucket matches the gt bucket.
    # Mapping is always populated for every bucket; empty buckets have
    # ``n=0`` and ``mae=None``. See :class:`DepthBucket` for the thresholds.
    n_by_bucket: dict[DepthBucket, int]
    mae_by_bucket_mm: dict[DepthBucket, float | None]
    pct_correct_bucket: float | None


def load_labels(path: Path) -> list[LabelRow]:
    """Parse a labels CSV. Rows with blank ``depth_mm`` are skipped (pending measurement)."""
    rows: list[LabelRow] = []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for raw in reader:
            depth_raw = (raw.get("depth_mm") or "").strip()
            if not depth_raw:
                logger.info("skipping %s/%s: no depth_mm", raw.get("tyre_id"), raw.get("zone"))
                continue
            position_raw = (raw.get("position") or "").strip() or None
            rows.append(
                LabelRow(
                    tyre_id=(raw.get("tyre_id") or "").strip(),
                    position=TyrePosition(position_raw) if position_raw else None,
                    zone=TreadZone((raw.get("zone") or "").strip()),
                    depth_mm=float(depth_raw),
                    photo_files=tuple(
                        p.strip() for p in (raw.get("photo_files") or "").split(";") if p.strip()
                    ),
                    lighting=(raw.get("lighting") or "").strip(),
                    phone=(raw.get("phone") or "").strip(),
                    reference=(raw.get("reference") or "").strip(),
                    notes=(raw.get("notes") or "").strip(),
                )
            )
    return rows


def _group_by_tyre(rows: Sequence[LabelRow]) -> dict[str, list[LabelRow]]:
    grouped: dict[str, list[LabelRow]] = {}
    for r in rows:
        grouped.setdefault(r.tyre_id, []).append(r)
    return grouped


def _tyre_photo_paths(tyre_rows: Sequence[LabelRow], photos_root: Path, tyre_id: str) -> list[Path]:
    """Resolve the unique photo paths for a tyre.

    ``photo_files`` entries are relative to ``photos_root``; the per-capture-type
    subfolder (e.g. ``tyre1_coin/``, ``tyre1_30degree/``) is encoded in the entry
    itself, since one tyre's shots live under several folders. ``tyre_id`` is
    kept as a grouping key for error reporting, not a path segment.
    """
    del tyre_id
    seen: list[str] = []
    for r in tyre_rows:
        for name in r.photo_files:
            if name not in seen:
                seen.append(name)
    return [photos_root / name for name in seen]


def _mean(xs: Iterable[float]) -> float | None:
    values = list(xs)
    return sum(values) / len(values) if values else None


def _coin_spec_for_tyre(tyre_rows: Sequence[LabelRow]) -> CoinSpec:
    """Resolve a single CoinSpec for a tyre from its labelled rows.

    Takes the first non-empty ``reference`` token; empty/unknown fall back to
    the €1 nominal spec via :func:`coin_spec_for_reference`. If the tyre's
    rows disagree on a known reference, this returns the first listed and the
    disagreement is logged.
    """
    refs = [r.reference.strip().lower() for r in tyre_rows if r.reference.strip()]
    unique = set(refs)
    if len(unique) > 1:
        logger.warning("tyre has mixed coin references %s; using %s", unique, refs[0])
    return coin_spec_for_reference(refs[0] if refs else "")


def evaluate(
    rows: Sequence[LabelRow],
    photos_root: Path,
    measurer: object | None = None,
    *,
    method: str,
) -> EvalReport:
    """Run the L3 measurer on every tyre in ``rows`` and compute the metrics.

    By default, calls :func:`rodi.tread.measure.measure_tread` directly with a
    per-tyre :class:`CoinSpec` resolved from the ``reference`` column (so €2
    rows use €2 nominal rim/diameter). Pass ``measurer`` to inject a fake for
    the metric-logic tests; a positional measurer takes the old protocol
    signature (``images, element_id=..., position=...``) and does not receive
    ``coin_spec``.
    """
    errors: list[ZoneError] = []
    by_tyre = _group_by_tyre(rows)
    for tyre_id, tyre_rows in by_tyre.items():
        position = next((r.position for r in tyre_rows if r.position is not None), None)
        coin_spec = _coin_spec_for_tyre(tyre_rows)
        for r in tyre_rows:
            photos = [photos_root / name for name in r.photo_files]
            if measurer is None:
                result = _measure_tread(
                    photos,
                    element_id=tyre_id,
                    position=position,
                    coin_spec=coin_spec,
                    zone_hint=r.zone,
                )
            else:
                result = measurer(photos, element_id=tyre_id, position=position)  # type: ignore[operator]
            predicted = {z.zone: (z.depth_mm, z.status) for z in result.zones}
            pred_mm, status = predicted.get(r.zone, (None, result.status))
            abs_err = None if pred_mm is None else abs(pred_mm - r.depth_mm)
            errors.append(
                ZoneError(
                    tyre_id=tyre_id,
                    zone=r.zone,
                    ground_truth_mm=r.depth_mm,
                    predicted_mm=pred_mm,
                    status=status,
                    abs_error_mm=abs_err,
                )
            )

    measured = [e for e in errors if e.abs_error_mm is not None and e.predicted_mm is not None]
    mae_overall = _mean(e.abs_error_mm for e in measured if e.abs_error_mm is not None)
    mae_by_zone: dict[TreadZone, float | None] = {}
    for zone in ZONE_ORDER:
        mae_by_zone[zone] = _mean(
            e.abs_error_mm for e in measured if e.zone == zone and e.abs_error_mm is not None
        )
    bias = _mean(e.predicted_mm - e.ground_truth_mm for e in measured if e.predicted_mm is not None)
    pct_full = _share_within(measured, FULL_POINTS_MAE_MM)
    pct_partial = _share_within(measured, PARTIAL_POINTS_MAE_MM)
    worst = tuple(sorted(measured, key=lambda e: -(e.abs_error_mm or 0.0))[:WORST_CASES_SHOWN])
    n_by_bucket, mae_by_bucket = _bucket_breakdown(measured)
    pct_correct_bucket = _share_matching_bucket(measured)
    return EvalReport(
        method=method,
        n_tyres=len(by_tyre),
        n_zones=len(errors),
        n_unmeasurable=len(errors) - len(measured),
        mae_overall_mm=mae_overall,
        mae_by_zone_mm=mae_by_zone,
        bias_mm=bias,
        pct_within_full=pct_full,
        pct_within_partial=pct_partial,
        worst_cases=worst,
        n_by_bucket=n_by_bucket,
        mae_by_bucket_mm=mae_by_bucket,
        pct_correct_bucket=pct_correct_bucket,
    )


def _bucket_breakdown(
    measured: Sequence[ZoneError],
) -> tuple[dict[DepthBucket, int], dict[DepthBucket, float | None]]:
    """Group measured errors by ground-truth bucket; return per-bucket count and MAE.

    The split surfaces a blind spot the aggregate MAE hides: if every labelled
    zone is deep (CORRECT band, >= 4 mm), the overall MAE says nothing about
    the critical ILLEGAL/CHANGE region near the 1.6 mm legal threshold. The
    per-bucket breakdown reports ``n`` so a reader can tell "no data" apart
    from "measured and accurate".
    """
    n: dict[DepthBucket, int] = dict.fromkeys(_BUCKET_ORDER, 0)
    errs: dict[DepthBucket, list[float]] = {b: [] for b in _BUCKET_ORDER}
    for e in measured:
        if e.abs_error_mm is None:
            continue
        bucket = bucket_for(e.ground_truth_mm)
        n[bucket] += 1
        errs[bucket].append(e.abs_error_mm)
    mae: dict[DepthBucket, float | None] = {b: _mean(errs[b]) for b in _BUCKET_ORDER}
    return n, mae


def _share_matching_bucket(measured: Sequence[ZoneError]) -> float | None:
    """Return the share of zones whose predicted bucket matches the gt bucket, in %.

    This is closer to the jury's actual question ("does the workshop get the
    right traffic-light verdict?") than millimetre MAE.
    """
    if not measured:
        return None
    hits = 0
    total = 0
    for e in measured:
        if e.predicted_mm is None:
            continue
        total += 1
        if bucket_for(e.predicted_mm) is bucket_for(e.ground_truth_mm):
            hits += 1
    if total == 0:
        return None
    return 100.0 * hits / total


def _share_within(measured: Sequence[ZoneError], threshold_mm: float) -> float | None:
    if not measured:
        return None
    hits = sum(1 for e in measured if (e.abs_error_mm or 0.0) <= threshold_mm)
    return 100.0 * hits / len(measured)


def _fmt(value: float | None, unit: str, digits: int = 2) -> str:
    return f"{value:.{digits}f} {unit}" if value is not None else "—"


_BUCKET_RANGE_LABELS: dict[DepthBucket, str] = {
    DepthBucket.ILLEGAL: "< 1.6 mm",
    DepthBucket.CHANGE: "1.6-3 mm",
    DepthBucket.PLAN: "3-4 mm",
    DepthBucket.CORRECT: ">= 4 mm",
}


def _bucket_range_label(bucket: DepthBucket) -> str:
    return _BUCKET_RANGE_LABELS[bucket]


def format_report_md(report: EvalReport) -> str:
    lines = [
        f"## L3 eval — method `{report.method}`",
        "",
        f"- Tyres: {report.n_tyres}",
        f"- Zones evaluated: {report.n_zones}",
        f"- Unmeasurable: {report.n_unmeasurable}"
        f" ({100 * report.n_unmeasurable / max(report.n_zones, 1):.0f}%)",
        f"- **MAE overall**: {_fmt(report.mae_overall_mm, 'mm')}",
        f"- Bias (signed mean): {_fmt(report.bias_mm, 'mm')}",
        f"- % zones within {FULL_POINTS_MAE_MM} mm: {_fmt(report.pct_within_full, '%', 1)}",
        f"- % zones within {PARTIAL_POINTS_MAE_MM} mm: {_fmt(report.pct_within_partial, '%', 1)}",
        f"- % zones in correct traffic-light bucket: {_fmt(report.pct_correct_bucket, '%', 1)}",
        "",
        "### MAE by zone",
        "| zone | MAE |",
        "|------|-----|",
    ]
    for zone, mae in report.mae_by_zone_mm.items():
        lines.append(f"| {zone.value} | {_fmt(mae, 'mm')} |")
    lines += [
        "",
        "### MAE by traffic-light bucket (grouped by ground-truth depth)",
        "| bucket | depth range | n | MAE |",
        "|--------|-------------|---|-----|",
    ]
    for bucket in _BUCKET_ORDER:
        lines.append(
            f"| {bucket.value} | {_bucket_range_label(bucket)} |"
            f" {report.n_by_bucket.get(bucket, 0)} |"
            f" {_fmt(report.mae_by_bucket_mm.get(bucket), 'mm')} |"
        )
    if report.worst_cases:
        lines += [
            "",
            "### Worst 5 cases",
            "| tyre | zone | gt (mm) | pred (mm) | abs err (mm) |",
            "|------|------|---------|-----------|--------------|",
        ]
        for e in report.worst_cases:
            pred_str = f"{e.predicted_mm:.1f}" if e.predicted_mm is not None else "—"
            err_str = f"{e.abs_error_mm:.2f}" if e.abs_error_mm is not None else "—"
            lines.append(
                f"| {e.tyre_id} | {e.zone.value} | {e.ground_truth_mm:.1f} | {pred_str} | {err_str} |"
            )
    return "\n".join(lines)


def report_as_json(report: EvalReport) -> dict[str, object]:
    return {
        "method": report.method,
        "n_tyres": report.n_tyres,
        "n_zones": report.n_zones,
        "n_unmeasurable": report.n_unmeasurable,
        "mae_overall_mm": report.mae_overall_mm,
        "mae_by_zone_mm": {z.value: v for z, v in report.mae_by_zone_mm.items()},
        "bias_mm": report.bias_mm,
        "pct_within_full": report.pct_within_full,
        "pct_within_partial": report.pct_within_partial,
        "pct_correct_bucket": report.pct_correct_bucket,
        "n_by_bucket": {b.value: report.n_by_bucket.get(b, 0) for b in _BUCKET_ORDER},
        "mae_by_bucket_mm": {b.value: report.mae_by_bucket_mm.get(b) for b in _BUCKET_ORDER},
        "full_threshold_mm": FULL_POINTS_MAE_MM,
        "partial_threshold_mm": PARTIAL_POINTS_MAE_MM,
    }


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eval.l3_eval", description=__doc__)
    parser.add_argument("--labels", type=Path, default=Path("data/own/tread/labels.csv"))
    parser.add_argument("--photos-root", type=Path, default=Path("data/own/tread"))
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of markdown.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _parse_args(argv)
    if not args.labels.exists():
        print(f"labels file not found: {args.labels}", file=sys.stderr)
        return 1
    rows = load_labels(args.labels)
    if not rows:
        print(
            f"no labelled rows in {args.labels} — collect gauge readings before running the eval",
            file=sys.stderr,
        )
        return 1
    # L3 accuracy eval always calls the real measurer directly (coin_spec per
    # tyre); the services registry's mock swap is irrelevant to measurement.
    services = get_services()
    if "measure_tread" in services.mocked:
        logger.warning("services.measure_tread is a mock; eval ignores it and runs the real pipeline")
    method = "rodi.tread.measure_tread"
    report = evaluate(rows, args.photos_root, method=method)
    if args.json:
        print(json.dumps(report_as_json(report), indent=2, sort_keys=True))
    else:
        print(format_report_md(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
