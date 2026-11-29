"""Correction script: ``python -m rodi.cli <level> <inputs...>`` -> one JSON per element (D-010).

Levels:
  1  tyre code text   inputs are code strings, or .txt files with one code per line
  2  sidewall photo   inputs are images or folders; one element per image (``--group dir``: per folder)
  3  tread photos     inputs are tyre folders or images; one element per tyre (1-3 photos), see --group
                      (folders are searched recursively; nested ids join the path: car1/FL -> car1_FL)
  5  360 video        inputs are videos or folders of videos; one element per video
  all                 canonical test set (D-018): ``all <root>`` runs every existing <root>/l1 l2 l3 l5 folder
  schema              export the contract JSON Schemas (for the Flutter app) to --out (default docs/schema)
  diff                L5 extra: ``diff <check_in.json> <check_out.json>`` (two L5 result JSONs) -> one
                      WalkaroundDiff JSON on stdout (+ ``--out DIR/diff_<in>__<out>.json``); exit 2 if a file
                      is missing or not a valid L5 result

Output: JSON Lines on stdout (one element per line, sorted keys). With ``--out DIR`` also writes
``DIR/<element_id>.json`` per element plus ``DIR/summary.json``. One bad element never stops the run: it is
reported with ``status: "error"``; so is every element of a level whose module does not exist yet (unless
``--mock``). Exit code 0 unless the invocation itself is invalid (2).

``all`` writes ``DIR/lN/...`` per level, each with ``results.csv`` (flat row per element, empty cell = not
measured), ``score.json`` where ``lN/labels.csv`` (L5: ``<id>.txt``) exists, a human score
table on stderr (stdout stays pure JSON Lines) and ``DIR/summary.json``.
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
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from rodi import scoring
from rodi.contracts import (
    PUBLIC_MODELS,
    SCHEMA_VERSION,
    InspectionKind,
    Meta,
    RunSummary,
    Status,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyrePosition,
    WalkaroundResult,
)
from rodi.scoring import IMAGE_EXTS, VIDEO_EXTS, safe_id
from rodi.services import Services, get_services

logger = logging.getLogger("rodi.cli")

# Photo-number / zone suffix of a tread photo: FL_1.jpg, FL-2.jpg, FL_a.jpg, FL_inner.jpg (not "tyre_01")
_PHOTO_SUFFIX = re.compile(
    r"^(?P<tyre>.+?)[_-](?P<photo>[1-3]|[a-c]|inner|centre|center|outer|in|mid|out)$", re.IGNORECASE
)
MAX_PHOTOS_PER_TYRE = 3  # spec: 1-3 tread photos per tyre
_POSITION_TOKEN = re.compile(r"(?:^|[^a-z])(fl|fr|rl|rr)(?:$|[^a-z])", re.IGNORECASE)

AnyLevelResult = TyreCodeResult | TreadResult | WalkaroundResult
Level = Literal[1, 2, 3, 5]
LEVELS: dict[str, Level] = {"1": 1, "2": 2, "3": 3, "5": 5}


@dataclass(frozen=True)
class Element:
    """One graded unit: an id plus either a text (L1) or files (L2/L3/L5)."""

    element_id: str
    text: str | None = None
    files: tuple[Path, ...] = ()
    missing: bool = False  # the input path does not exist: reported as an error row


def infer_position(element_id: str) -> TyrePosition | None:
    """FL/FR/RL/RR token in the id (e.g. ``car1_FL``) -> position; otherwise None."""
    match = _POSITION_TOKEN.search(element_id)
    return TyrePosition(match.group(1).upper()) if match else None


def _files_in(folder: Path, exts: frozenset[str]) -> list[Path]:
    """Direct files with a known extension; hidden/AppleDouble files (``._x.jpg``) are skipped."""
    return sorted(
        p
        for p in folder.iterdir()
        if p.is_file()
        and not p.name.startswith(".")
        and p.name.casefold() not in JUNK_FILES
        and p.suffix.lower() in exts
    )


JUNK_DIRS = frozenset({"__macosx"})  # archive/OS leftovers that are never test data
JUNK_FILES = frozenset({"thumbs.db", "desktop.ini"})


def _skippable_part(part: str) -> bool:
    return part.startswith(".") or part.casefold() in JUNK_DIRS


def _inside(folder: Path, exclude: Path | None) -> bool:
    if exclude is None:
        return False
    resolved = folder.resolve()
    return resolved == exclude or exclude in resolved.parents


def _image_folders(root: Path, exts: frozenset[str], exclude: Path | None = None) -> list[Path]:
    """``root`` and every visible subfolder (recursive) that directly contains matching files.

    Hidden folders, ``__MACOSX`` and ``exclude`` (the output folder, when it lives inside the input) are skipped.
    """
    skip = exclude.resolve() if exclude is not None else None
    folders = [root, *sorted(d for d in root.rglob("*") if d.is_dir())]
    visible = [
        d
        for d in folders
        if not any(_skippable_part(part) for part in d.relative_to(root).parts) and not _inside(d, skip)
    ]
    return [d for d in visible if _files_in(d, exts)]


def _missing_inputs(inputs: Sequence[str]) -> list[Path]:
    return [Path(raw) for raw in inputs if not Path(raw).exists()]


def _expand(inputs: Sequence[str], exts: frozenset[str], exclude: Path | None = None) -> list[Path]:
    paths: list[Path] = []
    for raw in inputs:
        path = Path(raw)
        if path.is_dir():
            paths.extend(f for d in _image_folders(path, exts, exclude) for f in _files_in(d, exts))
        elif path.is_file():
            paths.append(path)
        else:
            logger.warning("input not found: %s", raw)
    return paths


def _clean_text(text: str) -> str:
    return text.replace("\ufeff", "").strip()


def collect_l1(inputs: Sequence[str]) -> list[Element]:
    """Each argument is a code; an existing .txt file contributes one code per non-empty line."""
    texts: list[tuple[str, str]] = []
    for raw in inputs:
        path = Path(raw)
        if path.suffix.lower() == ".txt" and path.is_file():
            content = path.read_text(encoding="utf-8-sig", errors="replace")
            lines = [_clean_text(ln) for ln in content.splitlines()]
            texts.extend((f"{path.stem}_{i:03d}", ln) for i, ln in enumerate(lines, 1) if ln)
        else:
            texts.append((f"code_{len(texts) + 1:03d}", _clean_text(raw)))
    return [Element(element_id=safe_id(eid), text=text) for eid, text in texts]


def _prefix_groups(files: Sequence[Path]) -> dict[str, list[Path]]:
    groups: dict[str, list[Path]] = {}
    for path in sorted(files):
        match = _PHOTO_SUFFIX.match(path.stem)
        groups.setdefault(match.group("tyre") if match else path.stem, []).append(path)
    return groups


def tread_zone_of(path: Path) -> TreadZone | None:
    """Groove a tread photo shows, from its name (D-043): ``inner.jpg``, ``FL_centre.jpg``, ``FL-out.png``; else None.

    Same spellings as the ``zone`` column of ``labels.csv`` (``scoring.ZONE_ALIASES``).
    """
    zone = scoring.zone_key(re.split(r"[_-]", path.stem)[-1])
    return TreadZone(zone) if zone is not None else None


def group_tyre_photos(files: Sequence[Path], *, prefix: str | None, folder_id: str | None) -> list[Element]:
    """Group the photos of one folder (or loose files) into tyres; see D-010.

    1. Any file named ``<tyre>_<1-3|a-c|inner|centre|outer>`` -> group by ``<tyre>``.
    2. Else a folder with at most MAX_PHOTOS_PER_TYRE photos -> one tyre named after the folder.
    3. Else one tyre per photo.
    """

    def eid(key: str) -> str:
        # ``l3/FL/FL_inner.jpg``: the tyre is already named by its folder -> ``FL``, not ``FL_FL``.
        if prefix and (prefix == key or prefix.endswith(f"_{key}")):
            return safe_id(prefix)
        return safe_id(f"{prefix}_{key}" if prefix else key)

    if any(_PHOTO_SUFFIX.match(f.stem) for f in files):
        return [Element(eid(k), files=tuple(v)) for k, v in sorted(_prefix_groups(files).items())]
    if folder_id is not None and len(files) <= MAX_PHOTOS_PER_TYRE:
        return [Element(safe_id(folder_id), files=tuple(sorted(files)))]
    return [Element(eid(f.stem), files=(f,)) for f in sorted(files)]


def _folder_ids(root: Path, folder: Path) -> tuple[str | None, str]:
    """(prefix for grouped ids, id of the folder as a whole) relative to the input root."""
    rel = folder.relative_to(root).parts
    return ("_".join(rel) or None), ("_".join(rel) or root.resolve().name)


def collect_files(
    inputs: Sequence[str], exts: frozenset[str], group: str, exclude: Path | None = None
) -> list[Element]:
    """Group input files into elements. ``file``: one per file; ``dir``: one per folder; ``auto``: tyres."""
    if group == "file":
        return [Element(safe_id(p.stem), files=(p,)) for p in _expand(inputs, exts, exclude)]
    elements: list[Element] = []
    loose: list[Path] = []
    for raw in inputs:
        root = Path(raw)
        if not root.is_dir():
            loose.extend(_expand([raw], exts))
            continue
        for folder in _image_folders(root, exts, exclude):
            prefix, folder_id = _folder_ids(root, folder)
            files = _files_in(folder, exts)
            if group == "dir":
                elements.append(Element(safe_id(folder_id), files=tuple(files)))
            else:
                elements.extend(group_tyre_photos(files, prefix=prefix, folder_id=folder_id))
    if group == "dir":
        elements.extend(Element(safe_id(p.stem), files=(p,)) for p in loose)
    else:
        elements.extend(group_tyre_photos(loose, prefix=None, folder_id=None))
    return elements


def dedupe_ids(elements: Sequence[Element]) -> list[Element]:
    """Make element ids unique (``x``, ``x_2``, ``x_3``...) in input order, never reusing an id."""
    used: set[str] = set()
    out: list[Element] = []
    for el in elements:
        candidate, n = el.element_id, 1
        while candidate in used:
            n += 1
            candidate = safe_id(f"{el.element_id[:58]}_{n}")
        used.add(candidate)
        out.append(el if candidate == el.element_id else replace(el, element_id=candidate))
    return out


SERVICE_OF: dict[Level, str] = {
    1: "parse_tyre_code",
    2: "read_sidewall",
    3: "measure_tread",
    5: "analyse_walkaround",
}


def run_element(
    level: Level, el: Element, services: Services, kind: InspectionKind, *, allow_mock: bool = False
) -> AnyLevelResult:
    """Process one element; any exception becomes an ``error`` result (never crashes the run).

    Without ``allow_mock`` a level whose module does not exist yet yields an error, never mock values.
    """
    if not allow_mock and SERVICE_OF[level] in services.mocked:
        return _error_result(
            level, el.element_id, "level not implemented yet (run with --mock for placeholders)"
        )
    if el.missing:
        name = el.files[0].name if el.files else el.element_id
        return _error_result(level, el.element_id, f"input not found: {name}")
    try:
        if level == 1:
            return services.parse_tyre_code(el.text or "", element_id=el.element_id)
        position = infer_position(el.element_id)
        if level == 2:
            return services.read_sidewall(el.files, element_id=el.element_id, position=position)
        if level == 3:
            zones = [tread_zone_of(f) for f in el.files]
            if any(z is not None for z in zones):
                return services.measure_tread(
                    el.files, element_id=el.element_id, position=position, zones=zones
                )
            # Untagged photos: call without ``zones`` so measurers predating D-043 still work.
            return services.measure_tread(el.files, element_id=el.element_id, position=position)
        return services.analyse_walkaround(el.files[0], element_id=el.element_id, kind=kind)
    except Exception as exc:
        logger.exception("element %s failed", el.element_id)
        return _error_result(level, el.element_id, f"{type(exc).__name__}: {exc}")


def _error_result(level: Level, element_id: str, reason: str) -> AnyLevelResult:
    status, method = Status.ERROR, "cli"
    if level == 1 or level == 2:
        return TyreCodeResult.failed(
            level=level, element_id=element_id, status=status, reason=reason, method=method
        )
    if level == 3:
        return TreadResult.failed(element_id=element_id, status=status, reason=reason, method=method)
    return WalkaroundResult.failed(element_id=element_id, status=status, reason=reason, method=method)


def to_output(result: BaseModel) -> dict[str, object]:
    """Adapter point (D-004): if RODI publishes a different JSON shape, convert here, not in the models."""
    return result.model_dump(mode="json")


def dump_json(payload: object) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def _load_walkaround(path: Path) -> WalkaroundResult:
    """Read one L5 result JSON; raises ValueError with a short reason (no file contents in the message)."""
    try:
        return WalkaroundResult.model_validate_json(path.read_bytes())
    except OSError as exc:
        raise ValueError(f"{path.name}: cannot read ({type(exc).__name__})") from exc
    except ValueError as exc:  # pydantic.ValidationError is a ValueError
        raise ValueError(f"{path.name}: not a valid L5 result") from exc


def run_diff(inputs: Sequence[str], *, out_dir: Path | None) -> int:
    """Check-in vs check-out diff of two L5 result JSONs; prints one JSON line. Exit 2 on unusable input."""
    if len(inputs) != 2:
        print("error: `diff` takes exactly two L5 result JSONs: <check_in> <check_out>", file=sys.stderr)
        return 2
    try:
        check_in, check_out = (_load_walkaround(Path(p)) for p in inputs)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if check_in.kind is InspectionKind.CHECK_OUT and check_out.kind is InspectionKind.CHECK_IN:
        print("error: files look swapped (first is a check-out, second a check-in)", file=sys.stderr)
        return 2
    from rodi.damage.diff import compare_walkarounds  # lazy: keeps `rodi.cli` import-light

    text = dump_json(to_output(compare_walkarounds(check_in, check_out)))
    if out_dir is not None:
        name = f"diff_{check_in.element_id}__{check_out.element_id}.json"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / name).write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write {name} to --out ({type(exc).__name__})", file=sys.stderr)
            return 2
    print(text)
    return 0


def export_schemas(out_dir: Path) -> list[Path]:
    """Write one JSON Schema per public contract model (consumed by the Flutter app)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for model in PUBLIC_MODELS:
        path = out_dir / f"{model.__name__}.schema.json"
        path.write_text(
            json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        written.append(path)
    return written


def _collect(level: Level, inputs: Sequence[str], group: str, exclude: Path | None = None) -> list[Element]:
    if level == 1:
        return collect_l1(inputs)
    if level == 5:
        return collect_files(inputs, VIDEO_EXTS, "file", exclude)
    default = "file" if level == 2 else "auto"
    return collect_files(inputs, IMAGE_EXTS, default if group == "default" else group, exclude)


def _missing_elements(inputs: Sequence[str]) -> list[Element]:
    """One element per nonexistent input path; ``run_element`` turns it into an ``error`` row."""
    return [
        Element(safe_id(p.stem or p.name or "input"), files=(p,), missing=True)
        for p in _missing_inputs(inputs)
    ]


def run_elements(
    level: Level,
    elements: Sequence[Element],
    *,
    out_dir: Path | None,
    kind: InspectionKind,
    mock: bool,
    emit: Callable[[str], None] = print,
    write_csv: bool = False,
) -> tuple[RunSummary, list[AnyLevelResult]]:
    """Run the given elements of one level; emit/write JSON, ``results.csv`` and ``summary.json``."""
    started = time.monotonic()
    services = get_services(use_mocks=mock)
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    results = [run_element(level, el, services, kind, allow_mock=mock) for el in elements]
    for result in results:
        line = dump_json(to_output(result))
        emit(line)
        if out_dir is not None:
            (out_dir / f"{result.element_id}.json").write_text(line + "\n", encoding="utf-8")
    summary = RunSummary(
        level=level,
        n_elements=len(results),
        by_status=dict(Counter(r.status for r in results)),
        element_ids=[r.element_id for r in results],
        elapsed_s=round(time.monotonic() - started, 3),
        meta=Meta(
            method="cli", created_at=datetime.now(UTC), extra={"mocked": ",".join(sorted(services.mocked))}
        ),
    )
    if out_dir is not None:
        if write_csv:
            scoring.write_results_csv(out_dir / "results.csv", level, results)
        (out_dir / "summary.json").write_text(dump_json(to_output(summary)) + "\n", encoding="utf-8")
    return summary, results


def run(level: Level, inputs: Sequence[str], *, out_dir: Path | None, group: str, kind: InspectionKind,
        mock: bool, emit: Callable[[str], None] = print) -> RunSummary:  # fmt: skip
    """Run every element of one level and emit/write its JSON. Returns the run summary."""
    elements = dedupe_ids(
        [*_collect(level, inputs, group), *(_missing_elements(inputs) if level != 1 else [])]
    )
    return run_elements(level, elements, out_dir=out_dir, kind=kind, mock=mock, emit=emit)[0]


# ------------------------------------------------------------------------------ `all` (D-018 test set)

ALL_LEVELS: tuple[Level, ...] = (1, 2, 3, 5)
LABELS_NAME = "labels.csv"
L1_CODES_COLUMNS = ("id", "text")


def collect_l1_folder(folder: Path) -> list[Element]:
    """``<folder>/*.txt`` (one code per line) and ``*.csv`` with ``id,text`` columns; labels.csv is skipped.

    One unreadable file is logged and skipped; the others still count.
    """
    elements: list[Element] = []
    for path in sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")):
        if path.name == LABELS_NAME or path.name.casefold() in JUNK_FILES:
            continue
        reader = {".txt": lambda p: collect_l1([str(p)]), ".csv": _l1_from_csv}.get(path.suffix.lower())
        if reader is None:
            continue
        try:
            elements.extend(reader(path))
        except (scoring.ScoringError, OSError, UnicodeDecodeError, csv.Error) as exc:
            logger.warning("L1 file %s skipped: %s", path.name, type(exc).__name__)
    return elements


def _l1_from_csv(path: Path) -> list[Element]:
    """``id,text`` rows (delimiter sniffed, cp1252 fallback via ``scoring.read_labels``)."""
    table = scoring.read_labels(path)
    if not set(L1_CODES_COLUMNS) <= table.columns:
        logger.warning("%s: expected columns %s, skipped", path.name, ",".join(L1_CODES_COLUMNS))
        return []
    pairs = [(r.get("id", ""), _clean_text(r.get("text", ""))) for r in table.rows]
    return [Element(safe_id(eid), text=text) for eid, text in pairs if eid and text]


def collect_level_dir(level: Level, folder: Path, exclude: Path | None = None) -> list[Element]:
    """Elements of one ``<root>/lN`` folder with the default grouping of that level.

    ``exclude`` (the ``--out`` folder when it sits inside the input) is never descended into.
    """
    if level == 1:
        return dedupe_ids(collect_l1_folder(folder))
    return dedupe_ids(_collect(level, [str(folder)], "default", exclude))


def _score_headline(score: dict[str, Any] | None) -> dict[str, object] | None:
    if score is None:
        return None
    keys = ("whole_code_accuracy", "mae_mm", "coverage", "f1_micro", "available", "labels_error", "mock")
    return {k: score[k] for k in keys if k in score}


def _run_level_dir(
    level: Level, folder: Path, level_out: Path | None, kind: InspectionKind, mock: bool
) -> dict[str, object]:
    """One level of ``all``: run, score if labels exist, return its entry for the top-level summary."""
    out_dir = level_out.parent if level_out else None
    exclude = None if out_dir is None or _inside(folder, out_dir.resolve()) else out_dir
    elements = collect_level_dir(level, folder, exclude)
    summary, results = run_elements(level, elements, out_dir=level_out, kind=kind, mock=mock, write_csv=True)
    try:
        score = scoring.score_level(level, results, folder)
    except Exception as exc:
        logger.exception("scoring level %s failed", level)
        score = {"available": False, "reason": f"scoring failed: {type(exc).__name__}", "mock": mock}
    if score is not None:
        print(scoring.format_table(level, score), file=sys.stderr)
        if level_out is not None:
            (level_out / "score.json").write_text(dump_json(score) + "\n", encoding="utf-8")
    return {
        "n_elements": summary.n_elements,
        "by_status": {k.value: v for k, v in sorted(summary.by_status.items())},
        "score": _score_headline(score),
        "error": None,
    }


def run_all(root: Path, *, out_dir: Path | None, kind: InspectionKind, mock: bool) -> int:
    """Run every existing ``<root>/lN`` folder; a failing level never stops the others. Exit code."""
    folders = {lv: root / f"l{lv}" for lv in ALL_LEVELS if (root / f"l{lv}").is_dir()}
    if not folders:
        print(f"error: no l1/l2/l3/l5 folder in {root}", file=sys.stderr)
        return 2
    levels: dict[str, object] = {}
    for level, folder in folders.items():
        try:
            levels[f"l{level}"] = _run_level_dir(
                level, folder, out_dir / f"l{level}" if out_dir else None, kind, mock
            )
        except Exception as exc:
            logger.exception("level %s failed", level)
            levels[f"l{level}"] = {"error": f"{type(exc).__name__}: {exc}"}
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": SCHEMA_VERSION, "levels": levels, "mock": mock}
        (out_dir / "summary.json").write_text(dump_json(payload) + "\n", encoding="utf-8")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m rodi.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("level", choices=["1", "2", "3", "5", "all", "schema", "diff"])
    parser.add_argument(
        "inputs",
        nargs="*",
        help="codes (L1), images/folders (L2/L3), videos (L5), the test-set root (all); a missing path yields an error row",
    )
    parser.add_argument("--out", type=Path, default=None, help="folder for <element_id>.json + summary.json")
    parser.add_argument(
        "--group",
        choices=["default", "file", "dir", "auto"],
        default="default",
        help="L2/L3 grouping. file: 1 per image (L2 default); dir: 1 per folder; auto (L3 default): "
        "FL_1.jpg + FL_2.jpg -> FL, else a folder of <=3 photos -> 1 tyre, else 1 tyre per photo",
    )
    parser.add_argument(
        "--kind", choices=[k.value for k in InspectionKind], default=InspectionKind.CHECK_IN.value
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="use rodi/mocks.py placeholders (never for graded runs; without it, unimplemented levels -> error)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log to stderr at INFO level")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, stream=sys.stderr)
    if args.level == "schema":
        for path in export_schemas(args.out or Path("docs/schema")):
            print(path)
        return 0
    if not args.inputs:
        print("error: no inputs given", file=sys.stderr)
        return 2
    if args.level == "diff":
        return run_diff(args.inputs, out_dir=args.out)
    if args.level == "all":
        root = Path(args.inputs[0])
        if len(args.inputs) != 1 or not root.is_dir():
            print("error: `all` takes exactly one existing test-set folder", file=sys.stderr)
            return 2
        return run_all(root, out_dir=args.out, kind=InspectionKind(args.kind), mock=args.mock)
    level = LEVELS[args.level]
    summary = run(
        level, args.inputs, out_dir=args.out, group=args.group, kind=InspectionKind(args.kind), mock=args.mock
    )
    if summary.n_elements == 0 or (level != 1 and len(_missing_inputs(args.inputs)) == len(args.inputs)):
        # error rows for missing paths were already emitted above; exit 2 only when nothing exists at all
        print("error: no usable inputs found", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
