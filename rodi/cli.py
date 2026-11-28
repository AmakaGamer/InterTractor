"""Correction script: ``python -m rodi.cli <level> <inputs...>`` -> one JSON per element (D-010).

Levels:
  1  tyre code text   inputs are code strings, or .txt files with one code per line
  2  sidewall photo   inputs are images or folders; one element per image (``--group dir``: per folder)
  3  tread photos     inputs are tyre folders or images; one element per tyre (1-3 photos), see --group
                      (folders are searched recursively; nested ids join the path: car1/FL -> car1_FL)
  5  360 video        inputs are videos or folders of videos; one element per video
  schema              export the contract JSON Schemas (for the Flutter app) to --out (default docs/schema)

Output: JSON Lines on stdout (one element per line, sorted keys). With ``--out DIR`` also writes
``DIR/<element_id>.json`` per element plus ``DIR/summary.json``. One bad element never stops the run: it is
reported with ``status: "error"``; so is every element of a level whose module does not exist yet (unless
``--mock``). Exit code 0 unless the invocation itself is invalid (2).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from rodi.contracts import (
    PUBLIC_MODELS,
    InspectionKind,
    Meta,
    RunSummary,
    Status,
    TreadResult,
    TyreCodeResult,
    TyrePosition,
    WalkaroundResult,
)
from rodi.services import Services, get_services

logger = logging.getLogger("rodi.cli")

IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".bmp", ".tif", ".tiff"})
VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"})
# Photo-number / zone suffix of a tread photo: FL_1.jpg, FL-2.jpg, FL_a.jpg, FL_inner.jpg (not "tyre_01")
_PHOTO_SUFFIX = re.compile(
    r"^(?P<tyre>.+?)[_-](?P<photo>[1-3]|[a-c]|inner|centre|center|outer|in|mid|out)$", re.IGNORECASE
)
MAX_PHOTOS_PER_TYRE = 3  # spec: 1-3 tread photos per tyre
_POSITION_TOKEN = re.compile(r"(?:^|[^a-z])(fl|fr|rl|rr)(?:$|[^a-z])", re.IGNORECASE)
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")

AnyLevelResult = TyreCodeResult | TreadResult | WalkaroundResult
Level = Literal[1, 2, 3, 5]
LEVELS: dict[str, Level] = {"1": 1, "2": 2, "3": 3, "5": 5}


@dataclass(frozen=True)
class Element:
    """One graded unit: an id plus either a text (L1) or files (L2/L3/L5)."""

    element_id: str
    text: str | None = None
    files: tuple[Path, ...] = ()


def safe_id(raw: str) -> str:
    """Filename-safe element id (contract pattern ``[A-Za-z0-9][A-Za-z0-9._-]{0,63}``)."""
    cleaned = _UNSAFE.sub("_", raw).strip("._-")[:64]
    return cleaned or "element"


def infer_position(element_id: str) -> TyrePosition | None:
    """FL/FR/RL/RR token in the id (e.g. ``car1_FL``) -> position; otherwise None."""
    match = _POSITION_TOKEN.search(element_id)
    return TyrePosition(match.group(1).upper()) if match else None


def _files_in(folder: Path, exts: frozenset[str]) -> list[Path]:
    """Direct files with a known extension; hidden/AppleDouble files (``._x.jpg``) are skipped."""
    return sorted(
        p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in exts
    )


def _image_folders(root: Path, exts: frozenset[str]) -> list[Path]:
    """``root`` and every non-hidden subfolder (recursive) that directly contains matching files."""
    folders = [root, *sorted(d for d in root.rglob("*") if d.is_dir())]
    visible = [d for d in folders if not any(part.startswith(".") for part in d.relative_to(root).parts)]
    return [d for d in visible if _files_in(d, exts)]


def _expand(inputs: Sequence[str], exts: frozenset[str]) -> list[Path]:
    paths: list[Path] = []
    for raw in inputs:
        path = Path(raw)
        if path.is_dir():
            paths.extend(f for d in _image_folders(path, exts) for f in _files_in(d, exts))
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


def group_tyre_photos(files: Sequence[Path], *, prefix: str | None, folder_id: str | None) -> list[Element]:
    """Group the photos of one folder (or loose files) into tyres; see D-010.

    1. Any file named ``<tyre>_<1-3|a-c|inner|centre|outer>`` -> group by ``<tyre>``.
    2. Else a folder with at most MAX_PHOTOS_PER_TYRE photos -> one tyre named after the folder.
    3. Else one tyre per photo.
    """

    def eid(key: str) -> str:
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


def collect_files(inputs: Sequence[str], exts: frozenset[str], group: str) -> list[Element]:
    """Group input files into elements. ``file``: one per file; ``dir``: one per folder; ``auto``: tyres."""
    if group == "file":
        return [Element(safe_id(p.stem), files=(p,)) for p in _expand(inputs, exts)]
    elements: list[Element] = []
    loose: list[Path] = []
    for raw in inputs:
        root = Path(raw)
        if not root.is_dir():
            loose.extend(_expand([raw], exts))
            continue
        for folder in _image_folders(root, exts):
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
        out.append(el if candidate == el.element_id else Element(candidate, el.text, el.files))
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
    try:
        if level == 1:
            return services.parse_tyre_code(el.text or "", element_id=el.element_id)
        position = infer_position(el.element_id)
        if level == 2:
            return services.read_sidewall(el.files, element_id=el.element_id, position=position)
        if level == 3:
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


def _collect(level: Level, inputs: Sequence[str], group: str) -> list[Element]:
    if level == 1:
        return collect_l1(inputs)
    if level == 5:
        return collect_files(inputs, VIDEO_EXTS, "file")
    default = "file" if level == 2 else "auto"
    return collect_files(inputs, IMAGE_EXTS, default if group == "default" else group)


def run(level: Level, inputs: Sequence[str], *, out_dir: Path | None, group: str, kind: InspectionKind,
        mock: bool, emit: Callable[[str], None] = print) -> RunSummary:  # fmt: skip
    """Run every element of one level and emit/write its JSON. Returns the run summary."""
    started = time.monotonic()
    services = get_services(use_mocks=mock)
    elements = dedupe_ids(_collect(level, inputs, group))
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
        (out_dir / "summary.json").write_text(dump_json(to_output(summary)) + "\n", encoding="utf-8")
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m rodi.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("level", choices=["1", "2", "3", "5", "schema"])
    parser.add_argument("inputs", nargs="*", help="codes (L1), images/folders (L2/L3), videos (L5)")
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
    level = LEVELS[args.level]
    summary = run(
        level, args.inputs, out_dir=args.out, group=args.group, kind=InspectionKind(args.kind), mock=args.mock
    )
    if summary.n_elements == 0:
        print("error: no usable inputs found", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
