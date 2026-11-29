"""L1/L2 accuracy eval on our own labelled sidewall photos (or a text-codes CSV for L1).

Usage (repo root, venv active)::

    python eval/l1l2_eval.py --labels data/own/sidewall/labels.csv --dry-run
    python eval/l1l2_eval.py --labels data/own/sidewall/labels.csv --split dev --variant overview \
        --out docs/experiments/l2.md
    python eval/l1l2_eval.py --mode l1 --labels data/own/sidewall/codes.csv   # text codes, no images

This is an eval, not a unit test: it measures accuracy and logs it; it asserts nothing about the score.
It never uploads anything itself (it only hands local paths to the injected reader) and never prints
transcriptions or plates: console output is counts and rates only.

labels.csv (UTF-8, one row per PHOTO; see docs/sidewall-capture.md): a blank cell means "not visible in this
photo" (expected null), ``-`` means "visible but I cannot decode it" (expected null as well).
Exit codes: 0 ok / dry-run done (also when the data folder is absent), 2 bad input or nothing to run.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:  # `python eval/l1l2_eval.py` puts eval/, not the repo root, on sys.path
    sys.path.insert(0, str(REPO_ROOT))

from rodi.contracts import SidewallReader, Status, TyreCodeResult, TyreMarking  # noqa: E402

logger = logging.getLogger("l1l2_eval")

# ------------------------------------------------------------------------------------------ constants

FIELDS: tuple[str, ...] = (
    "width_mm",
    "aspect_ratio",
    "rim_in",
    "load_index",
    "speed_symbol",
    "markings",
    "dot.week",
    "dot.year",
)
CONFIDENT_MIN = 0.85  # "confident" threshold; source: plan A-l2-sidewall section 7 (confident-wrong metric)
CALIBRATION_EDGES: tuple[float, ...] = (
    0.0,
    0.5,
    0.7,
    0.85,
    0.95,
    1.0,
)  # bucket lower edges; last is inclusive
# Construction words printed on almost every modern tyre: they carry no information for the report, so the
# markings metric ignores them in labels and predictions alike (the reader still outputs them).
UNSCORED_MARKINGS: frozenset[str] = frozenset({"RADIAL", "TUBELESS"})
UNREADABLE = "-"  # label value: visible on the tyre but the labeller could not decode it
SPLITS = ("dev", "held")
SPLIT_ALIASES = {"test": "held"}
SHOTS = ("size", "dot", "both", "wide")
LIGHTS = ("daylight", "indoor", "flash", "torch_grazing")
DISTANCES = ("near", "mid", "far")
ABSTAIN_STATUSES = (Status.UNMEASURABLE, Status.LOW_CONFIDENCE)
# Optional usage numbers a reader may report in meta.extra (averaged when present).
USAGE_KEYS = ("llm_calls", "input_tokens", "output_tokens", "cost_usd")

L2_REQUIRED_COLUMNS = ("file", "tyre_id", "split", *(f.replace(".", "_") for f in FIELDS))
L1_REQUIRED_COLUMNS = ("text", *(f.replace(".", "_") for f in FIELDS))
_SPEED_RE = re.compile(r"^([A-Z]|A[1-8])$")
_MARKING_VALUES = {m.value for m in TyreMarking}


class LabelsError(ValueError):
    """The labels CSV is missing, malformed or inconsistent (exit code 2)."""


# ------------------------------------------------------------------------------------------ data model


@dataclass(frozen=True)
class Sample:
    """One thing to evaluate: one photo (``--group file``), one tyre (``--group dir``) or one L1 text."""

    element_id: str
    tyre_id: str
    split: str
    expected: Mapping[str, Any]  # field -> None (blank) | UNREADABLE | canonical value
    images: tuple[Path, ...] = ()
    text: str | None = None
    ref_texts: tuple[str, ...] = ()  # verbatim size/DOT strings for the CER oracle


@dataclass(frozen=True)
class CellOutcome:
    field: str
    visible: bool  # label holds a decodable value
    predicted: bool  # reader returned a non-null value
    correct: bool  # visible: value equal; not visible: nothing predicted
    confidence: float | None


@dataclass
class SampleOutcome:
    element_id: str
    split: str
    status: str
    cells: list[CellOutcome] = field(default_factory=list)
    cer_edits: int | None = None
    cer_ref_len: int = 0
    usage: dict[str, float] = field(default_factory=dict)


# ------------------------------------------------------------------------------------------ labels


def _parse_cell(column: str, raw: str, *, row: int) -> Any:
    value = raw.strip()
    if not value:
        return None
    if value == UNREADABLE:
        return UNREADABLE
    try:
        if column in ("width_mm", "aspect_ratio", "load_index", "dot_week", "dot_year"):
            return int(value)
        if column == "rim_in":
            return float(value)
    except ValueError:
        raise LabelsError(f"row {row}: column '{column}' must be a number, '-' or blank") from None
    if column == "speed_symbol":
        if not _SPEED_RE.match(value.upper()):
            raise LabelsError(f"row {row}: column 'speed_symbol' is not a speed symbol")
        return value.upper()
    if column == "markings":
        parts = tuple(sorted({p.strip().upper() for p in value.split("|") if p.strip()}))
        bad = [p for p in parts if p not in _MARKING_VALUES]
        if bad:
            raise LabelsError(f"row {row}: column 'markings' has unknown values {bad}")
        return tuple(m for m in parts if m not in UNSCORED_MARKINGS) or None
    return value


def _choice(row: Mapping[str, str], column: str, allowed: Sequence[str], *, number: int) -> str:
    value = (row.get(column) or "").strip().lower()
    if value and value not in allowed:
        raise LabelsError(f"row {number}: column '{column}' must be one of {list(allowed)}")
    return value


def _read_rows(path: Path, required: Sequence[str]) -> list[tuple[int, dict[str, str]]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            header = [h.strip() for h in (reader.fieldnames or [])]
            missing = [c for c in required if c not in header]
            if missing:
                raise LabelsError(f"labels CSV is missing required columns: {missing}")
            rows = [
                (n, {(k or "").strip(): (v or "") for k, v in raw.items() if k is not None})
                for n, raw in enumerate(reader, start=2)
            ]
    except (UnicodeDecodeError, csv.Error) as exc:
        raise LabelsError(f"labels CSV is not valid UTF-8 CSV: {exc}") from None
    except OSError as exc:
        raise LabelsError(f"cannot read labels CSV: {exc.strerror}") from None
    return rows


def _expected_from_row(row: Mapping[str, str], *, number: int) -> dict[str, Any]:
    return {f: _parse_cell(f.replace(".", "_"), row.get(f.replace(".", "_"), ""), row=number) for f in FIELDS}


def _norm_split(row: Mapping[str, str], *, number: int, default: str | None = None) -> str:
    raw = (row.get("split") or "").strip().lower() or (default or "")
    split = SPLIT_ALIASES.get(raw, raw)
    if split not in SPLITS:
        raise LabelsError(f"row {number}: column 'split' must be one of {list(SPLITS)} (or 'test')")
    return split


def load_photo_samples(labels_csv: Path, *, group: str = "file") -> list[Sample]:
    """Parse + validate an L2 labels CSV. ``group='dir'`` merges the photos of one tyre into one sample."""
    rows = _read_rows(labels_csv, L2_REQUIRED_COLUMNS)
    base = labels_csv.parent
    photos: list[Sample] = []
    seen_files: set[str] = set()
    tyre_split: dict[str, str] = {}
    for number, row in rows:
        file_name = row["file"].strip()
        tyre_id = row["tyre_id"].strip()
        if not file_name or not tyre_id:
            raise LabelsError(f"row {number}: 'file' and 'tyre_id' are required")
        if file_name in seen_files:
            raise LabelsError(f"row {number}: duplicate file entry")
        seen_files.add(file_name)
        split = _norm_split(row, number=number)
        if tyre_split.setdefault(tyre_id, split) != split:
            raise LabelsError(
                f"row {number}: tyre '{tyre_id}' appears in both splits (leakage); split by tyre"
            )
        _choice(row, "shot", SHOTS, number=number)
        _choice(row, "light", LIGHTS, number=number)
        _choice(row, "distance", DISTANCES, number=number)
        refs = tuple(t.strip() for t in (row.get("size_text", ""), row.get("dot_text", "")) if t.strip())
        photos.append(
            Sample(
                element_id=Path(file_name).stem,
                tyre_id=tyre_id,
                split=split,
                expected=_expected_from_row(row, number=number),
                images=(base / file_name,),
                ref_texts=refs,
            )
        )
    if group == "file":
        return photos
    return _merge_by_tyre(photos)


def _merge_by_tyre(photos: Sequence[Sample]) -> list[Sample]:
    by_tyre: dict[str, list[Sample]] = {}
    for p in photos:
        by_tyre.setdefault(p.tyre_id, []).append(p)
    merged: list[Sample] = []
    for tyre_id, group in by_tyre.items():
        expected: dict[str, Any] = {}
        for f in FIELDS:
            values = [p.expected[f] for p in group if p.expected[f] not in (None, UNREADABLE)]
            if len(set(values)) > 1:
                raise LabelsError(f"tyre '{tyre_id}': photos disagree on '{f}'")
            if values:
                expected[f] = values[0]
            else:
                expected[f] = UNREADABLE if any(p.expected[f] == UNREADABLE for p in group) else None
        merged.append(
            Sample(
                element_id=tyre_id,
                tyre_id=tyre_id,
                split=group[0].split,
                expected=expected,
                images=tuple(img for p in group for img in p.images),
                ref_texts=tuple(t for p in group for t in p.ref_texts),
            )
        )
    return merged


def load_text_samples(codes_csv: Path) -> list[Sample]:
    """Parse + validate an L1 CSV (``text`` column + the same expected-field columns)."""
    samples: list[Sample] = []
    for number, row in _read_rows(codes_csv, L1_REQUIRED_COLUMNS):
        text = row["text"].strip()
        if not text:
            raise LabelsError(f"row {number}: 'text' is required")
        element_id = (row.get("tyre_id") or "").strip() or f"code{number}"
        samples.append(
            Sample(
                element_id=element_id,
                tyre_id=element_id,
                split=_norm_split(row, number=number, default="dev"),
                expected=_expected_from_row(row, number=number),
                text=text,
            )
        )
    return samples


def select_split(samples: Sequence[Sample], split: str) -> list[Sample]:
    wanted = SPLIT_ALIASES.get(split, split)
    return list(samples) if wanted == "all" else [s for s in samples if s.split == wanted]


def missing_images(samples: Sequence[Sample]) -> list[Path]:
    return [img for s in samples for img in s.images if not img.is_file()]


# ------------------------------------------------------------------------------------------ pure metrics


def extract_prediction(result: TyreCodeResult) -> dict[str, tuple[Any, float]]:
    """Field -> (value or None, confidence). Missing per-field confidence falls back to the overall one."""
    spec = result.spec
    values: dict[str, Any] = dict.fromkeys(FIELDS)
    if spec is not None:
        values.update(
            width_mm=spec.width_mm,
            aspect_ratio=spec.aspect_ratio,
            rim_in=spec.rim_in,
            load_index=spec.load_index,
            speed_symbol=spec.speed_symbol,
            markings=tuple(sorted(str(m.value) for m in spec.markings if m.value not in UNSCORED_MARKINGS))
            or None,
        )
        if spec.dot is not None:
            values.update({"dot.week": spec.dot.week, "dot.year": spec.dot.year})
    return {f: (v, float(result.field_confidence.get(f, result.confidence))) for f, v in values.items()}


def score_cells(expected: Mapping[str, Any], predicted: Mapping[str, tuple[Any, float]]) -> list[CellOutcome]:
    cells: list[CellOutcome] = []
    for f in FIELDS:
        label = expected.get(f)
        value, confidence = predicted.get(f, (None, 0.0))
        visible = label not in (None, UNREADABLE)
        cells.append(
            CellOutcome(
                field=f,
                visible=visible,
                predicted=value is not None,
                correct=(value == label) if visible else value is None,
                confidence=confidence if value is not None else None,
            )
        )
    return cells


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        for j, cb in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).upper()


TRANSCRIPTION_SEPARATOR = "|"  # field separator of the reader's transcription (size | DOT | markings)


def _concat_edits(parts: Sequence[str], hyp: str) -> tuple[int, int]:
    ref = "".join(parts)
    best = levenshtein(ref, hyp)
    if len(parts) == 2:
        best = min(best, levenshtein(parts[1] + parts[0], hyp))
    return best, len(ref)


def _segment_edits(parts: Sequence[str], segments: list[str]) -> tuple[int, int]:
    """Match each reference part to its closest unused segment; extra segments (markings) are not scored."""
    remaining = list(segments)
    edits = 0
    for part in parts:
        if not remaining:
            edits += len(part)
            continue
        distances = [levenshtein(part, seg) for seg in remaining]
        best = min(range(len(remaining)), key=distances.__getitem__)
        edits += distances[best]
        remaining.pop(best)
    return edits, sum(len(p) for p in parts)


def cer_edits(reference_parts: Sequence[str], transcription: str | None) -> tuple[int, int]:
    """(edit distance, reference length) on size and DOT text only, ignoring case/whitespace.

    Pipe-separated segments are matched to reference parts individually, so separators and markings do not
    inflate the error; an unseparated transcription is compared as one string (either part order)."""
    parts = [_squash(p) for p in reference_parts if p.strip()]
    segments = [_squash(t) for t in (transcription or "").split(TRANSCRIPTION_SEPARATOR) if t.strip()]
    if len(segments) > 1:
        return _segment_edits(parts, segments)
    return _concat_edits(parts, segments[0] if segments else "")


def _ratio(num: float, den: float) -> float | None:
    return None if den == 0 else num / den


def _bucket_label(confidence: float) -> str:
    edges = CALIBRATION_EDGES
    for lo, hi in pairwise(edges):
        if confidence < hi or hi == edges[-1]:
            return f"{lo:.2f}-{hi:.2f}"
    return f"{edges[-2]:.2f}-{edges[-1]:.2f}"


def _is_wrong(cells: Sequence[CellOutcome]) -> bool:
    return any(not c.correct for c in cells)


def _per_field_metrics(outcomes: Sequence[SampleOutcome]) -> dict[str, dict[str, float | None]]:
    per_field: dict[str, dict[str, float | None]] = {}
    for f in FIELDS:
        cells = [c for o in outcomes for c in o.cells if c.field == f]
        visible = [c for c in cells if c.visible]
        blank = [c for c in cells if not c.visible]
        per_field[f] = {
            "n_visible": len(visible),
            "accuracy": _ratio(sum(c.correct for c in visible), len(visible)),
            "coverage": _ratio(sum(c.predicted for c in visible), len(visible)),
            "n_blank": len(blank),
            "hallucination_rate": _ratio(sum(c.predicted for c in blank), len(blank)),
        }
    return per_field


def _calibration(predicted: Sequence[CellOutcome]) -> dict[str, dict[str, float]]:
    buckets: dict[str, list[bool]] = {}
    for c in predicted:
        buckets.setdefault(_bucket_label(c.confidence or 0.0), []).append(c.correct)
    return {
        label: {"n": len(v), "accuracy": sum(v) / len(v)}
        for label, v in sorted(buckets.items(), key=lambda kv: kv[0])
    }


def _usage_means(outcomes: Sequence[SampleOutcome]) -> dict[str, float | None]:
    usage: dict[str, float | None] = {}
    for key in USAGE_KEYS:
        values = [o.usage[key] for o in outcomes if key in o.usage]
        usage[f"mean_{key}"] = sum(values) / len(values) if values else None
    return usage


def _abstention_metrics(scored: Sequence[SampleOutcome]) -> tuple[float | None, int]:
    abstained = [o for o in scored if o.status in {s.value for s in ABSTAIN_STATUSES}]
    justified = [
        o for o in abstained if _is_wrong(o.cells) or not any(c.visible for c in o.cells)
    ]  # really wrong / blank
    return _ratio(len(justified), len(abstained)), len(abstained)


def summarize(outcomes: Sequence[SampleOutcome]) -> dict[str, Any]:
    """Aggregate per-sample outcomes into the metric dict (all rates in [0, 1] or None when undefined)."""
    predicted = [c for o in outcomes for c in o.cells if c.predicted]
    confident_wrong = [c for c in predicted if not c.correct and (c.confidence or 0.0) >= CONFIDENT_MIN]
    scored = [o for o in outcomes if o.cells]
    full_candidates = [o for o in scored if any(c.visible for c in o.cells)]
    full_match = _ratio(sum(not _is_wrong(o.cells) for o in full_candidates), len(full_candidates))
    abstention_precision, n_abstained = _abstention_metrics(scored)
    cer_rows = [o for o in outcomes if o.cer_edits is not None and o.cer_ref_len > 0]
    return {
        "n_samples": len(outcomes),
        "per_field": _per_field_metrics(outcomes),
        "full_code_match": full_match,
        "confident_wrong_rate": _ratio(len(confident_wrong), len(predicted)),
        "n_confident_wrong": len(confident_wrong),
        "n_predicted_cells": len(predicted),
        "cer": _ratio(sum(o.cer_edits or 0 for o in cer_rows), sum(o.cer_ref_len for o in cer_rows)),
        "status_distribution": dict(Counter(o.status for o in outcomes)),
        "calibration": _calibration(predicted),
        "abstention_precision": abstention_precision,
        "n_abstained": n_abstained,
        **_usage_means(outcomes),
    }


# ------------------------------------------------------------------------------------------ running


Runner = Callable[[Sample], TyreCodeResult]


def _usage_from(result: TyreCodeResult) -> dict[str, float]:
    extra = result.meta.extra
    return {
        k: float(v)
        for k in USAGE_KEYS
        if isinstance(v := extra.get(k), int | float) and not isinstance(v, bool)
    }


def evaluate(
    samples: Sequence[Sample], run: Runner, *, with_cer: bool
) -> tuple[list[SampleOutcome], dict[str, int]]:
    """Run every sample; missing files and reader exceptions are counted, never raised."""
    outcomes: list[SampleOutcome] = []
    counters = {"missing_files": 0, "skipped_samples": 0, "reader_exceptions": 0}
    for sample in samples:
        present = tuple(p for p in sample.images if p.is_file())
        counters["missing_files"] += len(sample.images) - len(present)
        if sample.images and not present:
            counters["skipped_samples"] += 1
            continue
        runnable = Sample(**{**sample.__dict__, "images": present})
        try:
            result = run(runnable)
        except Exception:  # eval must survive any reader bug; counted below
            logger.exception("reader raised on sample %s", sample.element_id)
            counters["reader_exceptions"] += 1
            outcomes.append(
                SampleOutcome(sample.element_id, sample.split, "exception", score_cells(sample.expected, {}))
            )
            continue
        outcome = SampleOutcome(
            element_id=sample.element_id,
            split=sample.split,
            status=str(result.status.value),
            cells=score_cells(sample.expected, extract_prediction(result)),
            usage=_usage_from(result),
        )
        if with_cer and sample.ref_texts:
            outcome.cer_edits, outcome.cer_ref_len = cer_edits(sample.ref_texts, result.transcription)
        outcomes.append(outcome)
    return outcomes, counters


def format_markdown_row(
    metrics: Mapping[str, Any], *, variant: str, split: str, mode: str, when: date, note: str = ""
) -> str:
    def pct(x: float | None) -> str:
        return "n/a" if x is None else f"{100 * x:.1f}%"

    fields = metrics["per_field"]
    acc = ", ".join(f"{f}={pct(fields[f]['accuracy'])}" for f in FIELDS)
    secondary = (
        f"confident-wrong {pct(metrics['confident_wrong_rate'])}; CER {pct(metrics['cer'])}; "
        f"calls/photo {metrics.get('mean_llm_calls') if metrics.get('mean_llm_calls') is not None else 'n/a'}"
    )
    change = f"variant={variant}; n={metrics['n_samples']}; mode={mode}" + (f"; {note}" if note else "")
    return f"| {when.isoformat()} | {mode}-{variant}-{split} | (fill) | {change} | {acc} | {secondary} | (fill) |"


def append_markdown_row(out: Path, row: str) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    needs_newline = (
        out.exists() and out.stat().st_size > 0 and not out.read_text(encoding="utf-8").endswith("\n")
    )
    with out.open("a", encoding="utf-8") as handle:
        handle.write(("\n" if needs_newline else "") + row + "\n")


# ------------------------------------------------------------------------------------------ CLI


def _default_reader() -> SidewallReader:
    from rodi.services import get_services  # runtime only: real module may not exist yet

    services = get_services(use_mocks=False)
    if "read_sidewall" in services.mocked:
        raise LabelsError("no real sidewall reader available (read_sidewall is still mocked)")
    return services.read_sidewall


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="L1/L2 sidewall eval on our own labelled data.")
    p.add_argument("--labels", type=Path, required=True)
    p.add_argument("--mode", choices=("l2", "l1"), default="l2", help="l2 = photos, l1 = text codes CSV")
    p.add_argument("--split", choices=("dev", "held", "test", "all"), default="dev")
    p.add_argument(
        "--group", choices=("file", "dir"), default="file", help="one reader call per photo or per tyre"
    )
    p.add_argument(
        "--variant",
        default="baseline",
        choices=(
            "baseline",
            "overview",
            "overview_tiles",
            "overview_tiles_upright",
            "no_tiebreak",
            "verify_always",
        ),
        help="L2 read strategy (rodi.tyre.sidewall.STRATEGIES); also the label of the logged row",
    )
    p.add_argument(
        "--dry-run", action="store_true", help="validate the CSV and list missing files; no model calls"
    )
    p.add_argument("--out", type=Path, default=None, help="experiments log to append one markdown row to")
    p.add_argument("--note", default="")
    p.add_argument("--reference-date", type=date.fromisoformat, default=None, help="L1 only, YYYY-MM-DD")
    return p


def _load_chosen(args: argparse.Namespace) -> tuple[list[Sample], list[Sample]] | None:
    """(all samples, chosen split) or None after printing why the labels cannot be used."""
    try:
        samples = (
            load_text_samples(args.labels)
            if args.mode == "l1"
            else load_photo_samples(args.labels, group=args.group)
        )
    except LabelsError as exc:
        print(f"labels error: {exc}", file=sys.stderr)
        return None
    return samples, select_split(samples, args.split)


def _make_runner(args: argparse.Namespace, reader: SidewallReader | None) -> Runner:
    """Per-sample runner for the chosen mode; raises ``LabelsError`` when no real reader exists."""
    if args.mode == "l1":
        from rodi.tyre import parse_tyre_code

        def run_l1(s: Sample) -> TyreCodeResult:
            return parse_tyre_code(s.text or "", element_id=s.element_id, reference_date=args.reference_date)

        return run_l1
    if reader is not None:  # injected (tests): the variant is only a label

        def run_injected(s: Sample) -> TyreCodeResult:
            return reader(list(s.images), element_id=s.element_id)

        return run_injected
    _default_reader()  # refuses to run when read_sidewall is still mocked
    from rodi.tyre.sidewall import read_sidewall

    def run_l2(s: Sample) -> TyreCodeResult:
        return read_sidewall(list(s.images), element_id=s.element_id, strategy=args.variant)

    return run_l2


def _report(metrics: dict[str, Any], args: argparse.Namespace) -> None:
    print(json.dumps(metrics, indent=2, sort_keys=True))
    if args.out is not None:
        row = format_markdown_row(
            metrics, variant=args.variant, split=args.split, mode=args.mode, when=date.today(), note=args.note
        )
        append_markdown_row(args.out, row)
        print(f"appended row to {args.out}")


def main(argv: Sequence[str] | None = None, *, reader: SidewallReader | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if not args.labels.is_file():
        print(f"labels file not found: {args.labels} (collect photos per docs/sidewall-capture.md first)")
        return 0 if args.dry_run else 2
    loaded = _load_chosen(args)
    if loaded is None:
        return 2
    samples, chosen = loaded
    missing = missing_images(chosen)
    print(
        f"labels OK: {len(samples)} samples, {len(chosen)} in split '{args.split}', {len(missing)} image files not found"
    )
    if missing:
        print("missing (first 5): " + ", ".join(p.name for p in missing[:5]))
    if args.dry_run:
        return 0
    if not chosen:
        print("nothing to evaluate in this split", file=sys.stderr)
        return 2
    started = time.monotonic()
    try:
        run = _make_runner(args, reader)
    except LabelsError as exc:
        print(f"cannot run: {exc}", file=sys.stderr)
        return 2
    outcomes, counters = evaluate(chosen, run, with_cer=args.mode == "l2")
    _report({**summarize(outcomes), **counters, "wall_time_s": round(time.monotonic() - started, 2)}, args)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    raise SystemExit(main())
