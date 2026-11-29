"""Flat ``results.csv`` rows and built-in scoring of the correction script (D-018, docs/CONTRACT.md 4.1).

Pure functions over contract models: no model calls, no image access. Honest by construction:
an element that is unmeasurable/error (or has no value for a labelled field) counts as WRONG for L1/L2 and is
listed in ``refused``; for L3 a missing zone is excluded from the error statistics but reported through
``n_missing`` and ``coverage``. Scores of mock results carry ``"mock": true``.
"""

from __future__ import annotations

import csv
import importlib
import io
import logging
import math
import re
import sys
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import fmean
from typing import Any

from rodi.contracts import (
    ZONE_ORDER,
    Origin,
    Status,
    TreadResult,
    TyreCodeResult,
    TyreMarking,
    WalkaroundResult,
)

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent

BASE_COLUMNS: tuple[str, ...] = ("element_id", "status", "origin", "confidence", "needs_verification")
L12_FIELDS: tuple[str, ...] = (
    "width_mm",
    "aspect_ratio",
    "construction",
    "rim_in",
    "load_index",
    "speed_symbol",
    "markings",
    "dot_week",
    "dot_year",
)
L12_COLUMNS: tuple[str, ...] = ("normalized", *L12_FIELDS)
L3_COLUMNS: tuple[str, ...] = ("inner_mm", "centre_mm", "outer_mm", "min_mm", "mean_mm", "category")
L5_COLUMNS: tuple[str, ...] = ("n_damages", "n_confirmed")
LEVEL_COLUMNS: dict[int, tuple[str, ...]] = {1: L12_COLUMNS, 2: L12_COLUMNS, 3: L3_COLUMNS, 5: L5_COLUMNS}
MARKING_JOIN = "+"
REFUSED_STATUSES = frozenset({Status.UNMEASURABLE, Status.ERROR})
# Accuracy bands for tread depth in mm; source: D-018 (grader-visible "% zones <= 0.5 / <= 1.0 mm").
TREAD_TOLERANCES_MM: tuple[float, ...] = (0.5, 1.0)
_NUMERIC_FIELDS = frozenset({"width_mm", "aspect_ratio", "rim_in", "load_index", "dot_week", "dot_year"})
_MARKING_VALUES = sorted((m.value for m in TyreMarking), key=len, reverse=True)
_MARKING_RE = re.compile("|".join(re.escape(v) for v in _MARKING_VALUES))
LABEL_DELIMITERS = ",;\t"
UNLABELLED_DOT_FIELDS = ("dot_week", "dot_year")  # blank label = not scored, but predictions are counted
# Zone spellings accepted in labels.csv; source: D-018 fixes inner|centre|outer, the rest are common variants.
ZONE_ALIASES = {
    "center": "centre",
    "middle": "centre",
    "mid": "centre",
    "in": "inner",
    "int": "inner",
    "interior": "inner",
    "out": "outer",
    "ext": "outer",
    "exterior": "outer",
}
_ZONE_VALUES = frozenset(z.value for z in ZONE_ORDER)
# Gauge sanity range in mm; source: guess (a tyre tread is never negative or deeper than ~12 mm; 30 only
# catches typos such as a pasted unit or a 1000x error).
GAUGE_MIN_MM, GAUGE_MAX_MM = 0.0, 30.0
IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".bmp", ".tif", ".tiff"})
VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"})
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")

AnyResult = TyreCodeResult | TreadResult | WalkaroundResult


class ScoringError(ValueError):
    """Labels file unreadable or malformed (message never contains label content)."""


def safe_id(raw: str) -> str:
    """Filename-safe element id (contract pattern ``[A-Za-z0-9][A-Za-z0-9._-]{0,63}``)."""
    cleaned = _UNSAFE.sub("_", raw).strip("._-")[:64]
    return cleaned or "element"


def csv_columns(level: int) -> tuple[str, ...]:
    return (*BASE_COLUMNS, *LEVEL_COLUMNS[level])


# ------------------------------------------------------------------------------------------ cell format


def _num(value: float | int) -> str:
    return f"{value:g}"


def _mm(value: float | None) -> str:
    return "" if value is None else f"{value:.1f}"


def _field_values(result: TyreCodeResult) -> dict[str, str | None]:
    """Prediction per L12 field as canonical strings (None = no value)."""
    spec = result.spec
    values: dict[str, str | None] = dict.fromkeys(L12_FIELDS)
    if spec is None:
        return values
    raw: dict[str, object] = {
        "width_mm": spec.width_mm,
        "aspect_ratio": spec.aspect_ratio,
        "construction": spec.construction.value if spec.construction else None,
        "rim_in": spec.rim_in,
        "load_index": spec.load_index,
        "speed_symbol": spec.speed_symbol,
        "dot_week": spec.dot.week if spec.dot else None,
        "dot_year": spec.dot.year if spec.dot else None,
    }
    for name, value in raw.items():
        values[name] = (
            None if value is None else str(_num(value) if isinstance(value, int | float) else value)
        )
    values["markings"] = MARKING_JOIN.join(sorted(m.value for m in spec.markings)) or None
    return values


def _l12_cells(result: TyreCodeResult) -> dict[str, str]:
    cells = {k: v or "" for k, v in _field_values(result).items()}
    cells["normalized"] = (result.spec.normalized if result.spec else None) or ""
    return cells


def _l3_cells(result: TreadResult) -> dict[str, str]:
    depth = {z.zone.value: z.depth_mm for z in result.zones}
    cells = {f"{zone.value}_mm": _mm(depth.get(zone.value)) for zone in ZONE_ORDER}
    cells.update(min_mm=_mm(result.min_mm), mean_mm=_mm(result.mean_mm))
    cells["category"] = result.category.value if result.category else ""
    return cells


def _l5_cells(result: WalkaroundResult) -> dict[str, str]:
    confirmed = sum(d.status.value == "confirmed" for d in result.damages)
    return {"n_damages": str(len(result.damages)), "n_confirmed": str(confirmed)}


def result_row(result: AnyResult) -> dict[str, str]:
    """One flat CSV row; an empty cell means "not measured" (never a guessed value)."""
    row = {
        "element_id": result.element_id,
        "status": result.status.value,
        "origin": result.origin.value,
        "confidence": f"{result.confidence:.2f}",
        "needs_verification": str(result.needs_verification).lower(),
    }
    if isinstance(result, TyreCodeResult):
        row.update(_l12_cells(result))
    elif isinstance(result, TreadResult):
        row.update(_l3_cells(result))
    else:
        row.update(_l5_cells(result))
    return row


def write_results_csv(path: Path, level: int, results: Sequence[AnyResult]) -> None:
    """``results.csv`` sorted by element_id, deterministic bytes (LF line ends)."""
    columns = csv_columns(level)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for result in sorted(results, key=lambda r: r.element_id):
            writer.writerow(result_row(result))


# ------------------------------------------------------------------------------------------ labels


@dataclass(frozen=True)
class Labels:
    """Parsed labels file: rows keyed by casefolded header names, values stripped."""

    rows: list[dict[str, str]]
    columns: frozenset[str]

    @classmethod
    def from_rows(cls, rows: Sequence[Mapping[str, str]]) -> Labels:
        return cls([dict(r) for r in rows], frozenset(k for r in rows for k in r))


def _decode(raw: bytes) -> str:
    """UTF-8 (BOM tolerated); Excel-on-Windows files fall back to cp1252."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _delimiter(header: str) -> str:
    """Sniff the header line; fall back to whichever of ';' / ',' is more frequent (Spanish Excel uses ';')."""
    try:
        found = csv.Sniffer().sniff(header, delimiters=LABEL_DELIMITERS).delimiter
        if header.count(found) > 0:
            return found
    except csv.Error:
        pass
    return ";" if header.count(";") > header.count(",") else ","


def read_labels(path: Path) -> Labels:
    """Labels CSV: delimiter sniffed, header keys strip+casefold, all-blank rows dropped."""
    try:
        text = _decode(path.read_bytes())
        header = next((ln for ln in text.splitlines() if ln.strip()), "")
        table = [
            [c.strip() for c in cells]
            for cells in csv.reader(io.StringIO(text), delimiter=_delimiter(header))
            if any(c.strip() for c in cells)
        ]
    except (OSError, csv.Error) as exc:
        raise ScoringError(f"cannot read labels file {path.name}: {type(exc).__name__}") from exc
    if not table:
        return Labels([], frozenset())
    keys = [k.casefold() for k in table[0]]
    return Labels([dict(zip(keys, row, strict=False)) for row in table[1:]], frozenset(keys))


def parse_number(text: str) -> float | None:
    """Finite float from a label cell; a single ',' with no '.' is a decimal comma. None if not a number."""
    value = text.strip()
    if value.count(",") == 1 and "." not in value:
        value = value.replace(",", ".")
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def norm_id(text: str) -> str:
    """Id used to match labels with elements: basename, media extension dropped, safe_id, casefolded."""
    name = re.split(r"[\\/]", text.strip())[-1]
    path = Path(name)
    if path.suffix.lower() in MEDIA_EXTS:
        name = path.stem
    return safe_id(name).casefold()


def _is_mock(results: Sequence[AnyResult]) -> bool:
    return any(r.origin is Origin.MOCK for r in results)


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _round(value: float | None, digits: int = 3) -> float | None:
    return None if value is None else round(value, digits)


def _labels_error(kind: str, labels: Labels, required: Sequence[str], mock: bool) -> dict[str, Any] | None:
    missing = [c for c in required if c not in labels.columns]
    if not missing:
        return None
    return {
        "level_kind": kind,
        "labels_error": f"labels file lacks required column(s): {', '.join(missing)}",
        "n": 0,
        "n_label_rows_skipped": len(labels.rows),
        "mock": mock,
    }


def _id_hint(label_ids: Sequence[str], unmatched: Sequence[str], element_ids: Sequence[str]) -> str | None:
    """Warn when most label ids find no element (typical: wrong naming scheme)."""
    if not label_ids or not element_ids or len(unmatched) * 2 <= len(label_ids):
        return None
    return f"label ids don't match element ids, e.g. {sorted(unmatched)[0]} vs {sorted(element_ids)[0]}"


# ------------------------------------------------------------------------------------------ L1 / L2


def _canon(field: str, text: str) -> str:
    """Canonical comparable form of a prediction or label cell."""
    value = text.strip()
    if field in _NUMERIC_FIELDS:
        number = parse_number(value)
        return value if number is None else _num(number)
    if field == "markings":
        upper = value.upper().replace("|", MARKING_JOIN).replace(" ", "")
        found = _MARKING_RE.findall(upper)
        rest = _MARKING_RE.sub("", upper).replace(MARKING_JOIN, "")
        return MARKING_JOIN.join(sorted({*found, *([f"?{rest}"] if rest else [])}))
    return value.upper()


def _scored_fields(labels: Labels) -> list[str]:
    """Columns that are scored. markings: an existing column scores blanks as "none expected"; others need a value."""
    return [
        f
        for f in L12_FIELDS
        if f in labels.columns and (f == "markings" or any(r.get(f) for r in labels.rows))
    ]


def _field_ok(
    field: str, result: TyreCodeResult | None, values: Mapping[str, str | None], label: str
) -> bool:
    if result is None or result.status in REFUSED_STATUSES:
        return False
    predicted = values[field]
    if predicted is None and field != "markings":
        return False
    return _canon(field, predicted or "") == _canon(field, label)


def _n_unlabelled(labels: Labels, values: Mapping[str, str | None], row: Mapping[str, str]) -> int:
    return sum(
        1 for f in UNLABELLED_DOT_FIELDS if f in labels.columns and not row.get(f) and values[f] is not None
    )


def score_l12(results: Sequence[TyreCodeResult], labels: Labels) -> dict[str, Any]:
    """Per-field and whole-code accuracy vs ``labels`` (key ``id``). Refusals/missing count wrong, see module doc."""
    error = _labels_error("tyre_code", labels, ("id",), _is_mock(results))
    if error:
        return error
    by_id = {norm_id(r.element_id): r for r in results}
    present = _scored_fields(labels)
    hits, totals = dict.fromkeys(present, 0), dict.fromkeys(present, 0)
    whole_ok = whole_n = skipped = unlabelled = 0
    refused: set[str] = set()
    missing: set[str] = set()
    label_ids: list[str] = []
    for row in labels.rows:
        label_id = row.get("id", "")
        if not label_id:
            skipped += 1
            continue
        label_ids.append(label_id)
        result = by_id.get(norm_id(label_id))
        if result is None:
            missing.add(label_id)
        elif result.status in REFUSED_STATUSES:
            refused.add(label_id)
        values = _field_values(result) if result is not None else dict.fromkeys(L12_FIELDS)
        unlabelled += _n_unlabelled(labels, values, row)
        scored = [f for f in present if row.get(f) or f == "markings"]
        ok = [_field_ok(f, result, values, row.get(f, "")) for f in scored]
        for f, good in zip(scored, ok, strict=True):
            totals[f] += 1
            hits[f] += good
        whole_n += bool(scored)
        whole_ok += bool(scored) and all(ok)
    return {
        "level_kind": "tyre_code",
        "n": whole_n,
        "fields": {f: {"n": totals[f], "accuracy": _rate(hits[f], totals[f])} for f in present},
        "whole_code_accuracy": _rate(whole_ok, whole_n),
        "n_unlabelled_predictions": unlabelled,
        "n_label_rows_skipped": skipped,
        "refused": sorted(refused),
        "missing_predictions": sorted(missing),
        "id_hint": _id_hint(label_ids, sorted(missing), [r.element_id for r in results]),
        "mock": _is_mock(results),
    }


# ------------------------------------------------------------------------------------------ L3


@dataclass
class _Gauge:
    depths_mm: dict[tuple[str, str], float]  # (norm tyre id, zone) -> mean gauge depth
    display: dict[str, str]  # norm tyre id -> id as written in the labels
    skipped: int = 0
    unknown_zones: set[str] = field(default_factory=set)


def zone_key(text: str) -> str | None:
    """Canonical zone value (``inner|centre|outer``) for a label/filename spelling, else None."""
    zone = text.strip().casefold()
    zone = ZONE_ALIASES.get(zone, zone)
    return zone if zone in _ZONE_VALUES else None


def _gauge_depths(labels: Labels) -> _Gauge:
    """Mean gauge depth per (tyre, zone); rows with a bad id/zone/depth are skipped and counted."""
    samples: dict[tuple[str, str], list[float]] = defaultdict(list)
    gauge = _Gauge({}, {})
    for row in labels.rows:
        tyre, zone_text = row.get("tyre_id", ""), row.get("zone", "")
        depth_mm = parse_number(row.get("depth_mm", ""))
        zone = zone_key(zone_text)
        if zone is None and zone_text:
            gauge.unknown_zones.add(zone_text)
        if not tyre or zone is None or depth_mm is None or not GAUGE_MIN_MM <= depth_mm <= GAUGE_MAX_MM:
            gauge.skipped += 1
            continue
        gauge.display.setdefault(norm_id(tyre), tyre)
        samples[(norm_id(tyre), zone)].append(depth_mm)
    gauge.depths_mm = {key: fmean(values) for key, values in samples.items()}
    return gauge


def _predicted_depth(result: TreadResult | None, zone: str) -> float | None:
    """Predicted depth rounded to the 0.1 mm of results.csv; None if refused or the zone is unmeasured."""
    if result is None or result.status in REFUSED_STATUSES:
        return None
    depth = next((z.depth_mm for z in result.zones if z.zone.value == zone), None)
    return None if depth is None else round(depth, 1)


def _tread_stats(errors: Mapping[str, list[float]]) -> dict[str, Any]:
    flat = [e for zone_errors in errors.values() for e in zone_errors]
    stats: dict[str, Any] = {
        "n_scored": len(flat),
        "mae_mm": _round(fmean(abs(e) for e in flat) if flat else None),
        "bias_mm": _round(fmean(flat) if flat else None),
        "per_zone_mae_mm": {
            z.value: _round(fmean(abs(e) for e in errors[z.value]) if errors.get(z.value) else None)
            for z in ZONE_ORDER
        },
    }
    for tol in TREAD_TOLERANCES_MM:
        stats[f"pct_within_{tol:g}_mm"] = _rate(sum(abs(e) <= tol for e in flat), len(flat))
    return stats


def score_l3(results: Sequence[TreadResult], labels: Labels) -> dict[str, Any]:
    """MAE/bias/% within tolerance per zone vs gauge; None zones count in ``n_missing``, not in the MAE."""
    error = _labels_error("tread", labels, ("tyre_id", "zone", "depth_mm"), _is_mock(results))
    if error:
        return error
    by_id = {norm_id(r.element_id): r for r in results}
    gauge = _gauge_depths(labels)
    errors: dict[str, list[float]] = defaultdict(list)
    refused: set[str] = set()
    missing: set[str] = set()
    n_missing = 0
    for (tyre_id, zone), truth in sorted(gauge.depths_mm.items()):
        result = by_id.get(tyre_id)
        if result is None:
            missing.add(gauge.display[tyre_id])
        elif result.status in REFUSED_STATUSES:
            refused.add(gauge.display[tyre_id])
        predicted = _predicted_depth(result, zone)
        if predicted is None:
            n_missing += 1
        else:
            errors[zone].append(predicted - truth)
    n_labelled = len(gauge.depths_mm)
    tyre_ids = set(gauge.display.values())
    return {
        "level_kind": "tread",
        "n_labelled": n_labelled,
        **_tread_stats(errors),
        "n_missing": n_missing,
        "coverage": _rate(n_labelled - n_missing, n_labelled),
        "n_label_rows_skipped": gauge.skipped,
        "unknown_zones": sorted(gauge.unknown_zones),
        "refused": sorted(refused),
        "missing_predictions": sorted(missing),
        "id_hint": _id_hint(sorted(tyre_ids), sorted(missing), [r.element_id for r in results]),
        "mock": _is_mock(results),
    }


# ------------------------------------------------------------------------------------------ L5


def _load_l5_modules() -> tuple[Any, Any]:
    eval_dir = str(REPO_ROOT / "eval")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    return importlib.import_module("l5_eval"), importlib.import_module("l5_gt")


def score_l5(results: Sequence[WalkaroundResult], txt_dir: Path) -> dict[str, Any]:
    """Precision/recall/F1 (eval/l5_eval.py matching) for every ``<id>.txt`` next to the videos.

    A malformed txt skips only that car (``labels_errors``); a txt without a video counts all its GT items as
    false negatives (``missing_predictions``). ``eval/`` is imported lazily; on failure the score says why.
    """
    try:
        l5_eval, l5_gt = _load_l5_modules()
    except Exception as exc:
        logger.exception("L5 scoring unavailable")
        return {"available": False, "reason": f"eval modules not importable: {type(exc).__name__}"}
    by_id = {norm_id(r.element_id): r for r in results}
    scores, refused, missing, bad = [], [], [], []
    for txt in sorted(p for p in txt_dir.glob("*.txt") if not p.name.startswith(".")):
        car = txt.stem
        result = by_id.get(norm_id(car))
        try:
            parsed = l5_gt.parse_txt(txt.read_text(encoding="utf-8-sig", errors="replace"))
            items = l5_eval.gt_items_for(car, l5_gt.build_car(car, parsed, None))
        except Exception:
            logger.exception("L5 ground truth %s unusable", txt.name)
            bad.append(car)
            continue
        if result is None:
            missing.append(car)
            result = WalkaroundResult.failed(
                element_id=safe_id(car), status=Status.ERROR, reason="no video for this txt", method="scoring"
            )
        elif result.status in REFUSED_STATUSES:
            refused.append(car)
        scores.append(l5_eval.score_car(car, items, result))
    metrics = l5_eval.summarize(scores)
    keep = ("cars", "n_gt", "n_pred", "tp", "fp", "fn", "precision", "recall", "f1_micro", "per_car")
    return {
        "available": True,
        "level_kind": "walkaround",
        **{k: metrics[k] for k in keep},
        "labels_errors": bad,
        "missing_predictions": missing,
        "refused": refused,
        "mock": _is_mock(results),
    }


# ------------------------------------------------------------------------------------------ dispatch


def score_level(level: int, results: Sequence[AnyResult], level_dir: Path) -> dict[str, Any] | None:
    """Score one level if its labels exist (``labels.csv``, or ``<id>.txt`` for L5); None = nothing to score."""
    if level == 5:
        l5 = [r for r in results if isinstance(r, WalkaroundResult)]
        return score_l5(l5, level_dir) if any(level_dir.glob("*.txt")) else None
    labels_path = level_dir / "labels.csv"
    if not labels_path.is_file():
        return None
    labels = read_labels(labels_path)
    if level == 3:
        return score_l3([r for r in results if isinstance(r, TreadResult)], labels)
    return score_l12([r for r in results if isinstance(r, TyreCodeResult)], labels)


EXTRA_LINES = {
    "id_hint": "WARNING",
    "n_label_rows_skipped": "label rows skipped",
    "unknown_zones": "unknown zones (skipped)",
    "labels_errors": "unusable ground-truth files",
    "n_unlabelled_predictions": "predictions where the label is blank (not scored)",
}


def format_table(level: int, score: Mapping[str, Any]) -> str:
    """Short human table for stderr."""
    pct: Callable[[object], str] = lambda v: "n/a" if v is None else f"{float(str(v)) * 100:.1f}%"  # noqa: E731
    head = f"L{level} score" + ("  [MOCK DATA - not a real score]" if score.get("mock") else "")
    lines = [head]
    if score.get("available") is False:
        lines.append(f"  unavailable: {score.get('reason')}")
    elif score.get("labels_error"):
        lines.append(f"  LABELS ERROR: {score['labels_error']}")
    elif score.get("level_kind") == "tyre_code":
        lines.append(f"  n={score['n']}  whole-code accuracy {pct(score['whole_code_accuracy'])}")
        lines += [f"  {f:<13}{pct(v['accuracy']):>8}  (n={v['n']})" for f, v in score["fields"].items()]
    elif score.get("level_kind") == "tread":
        lines.append(
            f"  zones n={score['n_labelled']}  coverage {pct(score['coverage'])}  "
            f"MAE {score['mae_mm']} mm  bias {score['bias_mm']} mm"
        )
        lines.append(
            f"  within 0.5 mm {pct(score['pct_within_0.5_mm'])}  within 1.0 mm {pct(score['pct_within_1_mm'])}"
        )
    else:
        lines.append(
            f"  cars={len(score['cars'])}  precision {pct(score['precision'])}  "
            f"recall {pct(score['recall'])}  F1 {pct(score['f1_micro'])}"
        )
    for key, text in EXTRA_LINES.items():
        if score.get(key):
            lines.append(f"  {text}: {score[key]}")
    if score.get("refused"):
        lines.append(f"  refused (counted wrong/missing): {', '.join(score['refused'])}")
    if score.get("missing_predictions"):
        lines.append(f"  no prediction for: {', '.join(score['missing_predictions'])}")
    return "\n".join(lines)
