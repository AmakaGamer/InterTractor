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
        photos = _tyre_photo_paths(tyre_rows, photos_root, tyre_id)
        position = next((r.position for r in tyre_rows if r.position is not None), None)
        if measurer is None:
            coin_spec = _coin_spec_for_tyre(tyre_rows)
            result = _measure_tread(photos, element_id=tyre_id, position=position, coin_spec=coin_spec)
        else:
            result = measurer(photos, element_id=tyre_id, position=position)  # type: ignore[operator]
        predicted = {z.zone: (z.depth_mm, z.status) for z in result.zones}
        for r in tyre_rows:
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
    )


def _share_within(measured: Sequence[ZoneError], threshold_mm: float) -> float | None:
    if not measured:
        return None
    hits = sum(1 for e in measured if (e.abs_error_mm or 0.0) <= threshold_mm)
    return 100.0 * hits / len(measured)


def _fmt(value: float | None, unit: str, digits: int = 2) -> str:
    return f"{value:.{digits}f} {unit}" if value is not None else "—"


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
        "",
        "### MAE by zone",
        "| zone | MAE |",
        "|------|-----|",
    ]
    for zone, mae in report.mae_by_zone_mm.items():
        lines.append(f"| {zone.value} | {_fmt(mae, 'mm')} |")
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
