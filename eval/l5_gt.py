"""Ground-truth builder for the L5 eval: RODI's per-car ``.txt`` tables -> ``ground_truth.json``.

Usage (repo root, venv active)::

    python eval/l5_gt.py                       # data/dataset/*.txt -> data/dataset/ground_truth.json
    python eval/l5_gt.py --dataset-dir DIR --out FILE --overrides FILE

Input per car (UTF-8): header lines ``Vehículo / Matrícula / Fuente / Recorrido``, a table
``# | Zona | Desperfecto | Seguridad | Dónde se ve`` and a ``Notas:`` block. Times are ``m:ss-m:ss``, several
ranges joined with `` y ``, a single point ``m:ss`` (zero-length range) or ``Todo el vídeo``.

The plate (``Matrícula``) is never read into the output. Per-car fixes live in the gitignored
``<dataset-dir>/gt_overrides.json``::

    {"carname": {"mirror_sides": true, "items": {"3": {"zones": [{"part": "front_wing", "side": "left"}]}}}}

``mirror_sides`` swaps left/right on every zone of that car (its txt uses the mirrored side convention);
``items.<number>.zones`` replaces the parsed zones of one row (applied after mirroring, taken as written).
Applied overrides are recorded in the output (``overrides_applied``). Exit codes: 0 ok (also when the dataset
folder is absent), 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:  # `python eval/l5_gt.py` puts eval/, not the repo root, on sys.path
    sys.path.insert(0, str(REPO_ROOT))

from rodi.contracts import CarZone, Side, TimeRange  # noqa: E402
from rodi.damage.zones import parse_damage_es, parse_zone_es  # noqa: E402

logger = logging.getLogger("l5_gt")

DEFAULT_DATASET_DIR = REPO_ROOT / "data" / "dataset"
FALLBACK_DIR = (
    REPO_ROOT / "data" / "l5"
)  # used when the dataset folder is read-only (it is shipped read-only)
GT_FILENAME = "ground_truth.json"
OVERRIDES_FILENAME = "gt_overrides.json"
HIGH_SEGURIDAD = frozenset({"alta", "media-alta"})  # "high" GT = Alta + Media-alta (plan A-l5 section 4)
_TIME_RE = re.compile(r"^(\d+):([0-5]\d)(?:\s*-\s*(\d+):([0-5]\d))?$")
_COLOUR_RE = re.compile(r"^(?P<vehicle>.*?)\s*\((?P<colour>[^()]*)\)\s*$")
_MIRROR = {Side.LEFT: Side.RIGHT, Side.RIGHT: Side.LEFT}


class GtError(ValueError):
    """The txt (or the overrides file) is malformed; the message never contains the offending text."""


@dataclass(frozen=True)
class ParsedTxt:
    vehicle: str
    colour: str | None
    route_es: str
    rows: list[dict[str, Any]]
    clean_claims_text: list[str]


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def parse_seen(cell: str) -> tuple[list[TimeRange], bool]:
    """``"0:10-0:14 y 0:46-0:48"`` -> ranges; ``"Todo el vídeo"`` -> ([], True); ``"0:00"`` -> one point range."""
    text = cell.strip()
    if _fold(text).startswith("todo el video"):
        return [], True
    ranges: list[TimeRange] = []
    for part in re.split(r"\s+y\s+", text):
        m = _TIME_RE.match(part.strip())
        if m is None:
            raise GtError("unparsable time cell")
        start_s = int(m.group(1)) * 60 + int(m.group(2))
        end_s = int(m.group(3)) * 60 + int(m.group(4)) if m.group(3) is not None else start_s
        if end_s < start_s:
            raise GtError("time range ends before it starts")
        ranges.append(TimeRange(start_s=float(start_s), end_s=float(end_s)))
    return ranges, False


def _header_value(lines: Sequence[str], key: str) -> str | None:
    folded_key = _fold(key)
    for line in lines:
        name, sep, value = line.partition(":")
        if sep and _fold(name.strip()) == folded_key:
            return value.strip()
    return None


def _clean_claim_segments(note_lines: Sequence[str]) -> list[str]:
    """Text fragments naming zones a note calls "sin daños": the part of a sentence before the phrase."""
    segments: list[str] = []
    for line in note_lines:
        folded = _fold(line)
        idx = folded.find("sin danos")
        if idx < 0:
            continue
        head = line[:idx].lstrip("- ").strip()
        head = re.split(r"[;:.]", head)[-1]
        for piece in re.split(r",|\s+y\s+", head):
            piece = piece.strip()
            if piece:
                segments.append(piece)
    return segments


def parse_txt(text: str) -> ParsedTxt:
    """Parse one RODI ficha. The plate line is skipped, never stored."""
    lines = text.splitlines()
    vehicle_raw = _header_value(lines, "Vehículo") or ""
    match = _COLOUR_RE.match(vehicle_raw)
    vehicle, colour = (match.group("vehicle"), match.group("colour")) if match else (vehicle_raw, None)
    route = _header_value(lines, "Recorrido") or ""

    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    in_notes = False
    for line in lines:
        if _fold(line).startswith("notas"):
            in_notes = True
            continue
        if in_notes:
            notes.append(line)
            continue
        cells = [c.strip() for c in line.split("|")]
        if len(cells) != 5 or not cells[0].isdigit():
            continue
        seen, whole = parse_seen(cells[4])
        rows.append(
            {
                "number": int(cells[0]),
                "zone_es": cells[1],
                "damage_es": cells[2],
                "seguridad": cells[3],
                "seen": seen,
                "seen_whole_video": whole,
            }
        )
    if not rows:
        raise GtError("no damage rows found")
    numbers = [r["number"] for r in rows]
    if len(numbers) != len(set(numbers)):
        raise GtError("duplicate row numbers")
    return ParsedTxt(vehicle, colour, route, rows, _clean_claim_segments(notes))


def mirror_zone(zone: CarZone) -> CarZone:
    return zone.model_copy(update={"side": _MIRROR.get(zone.side, zone.side) if zone.side else None})


def _dedupe_zones(zones: Sequence[CarZone]) -> list[CarZone]:
    seen: set[tuple[str, str | None]] = set()
    unique: list[CarZone] = []
    for z in zones:
        key = (z.part.value, z.side.value if z.side else None)
        if key not in seen:
            seen.add(key)
            unique.append(z)
    return unique


def build_car(car: str, parsed: ParsedTxt, overrides: Mapping[str, Any] | None) -> dict[str, Any]:
    ov = dict(overrides or {})
    mirror = bool(ov.get("mirror_sides", False))
    item_overrides: Mapping[str, Any] = ov.get("items", {}) or {}
    applied: list[str] = ["mirror_sides"] if mirror else []

    items: list[dict[str, Any]] = []
    for row in parsed.rows:
        zones = parse_zone_es(row["zone_es"])
        if mirror:
            zones = [mirror_zone(z) for z in zones]
        patch = item_overrides.get(str(row["number"]))
        if patch is not None and "zones" in patch:
            zones = [CarZone.model_validate(z) for z in patch["zones"]]
            applied.append(f"item:{row['number']}:zones")
        items.append(
            {
                "gt_id": f"{car}-{row['number']}",
                "number": row["number"],
                "zone_es": row["zone_es"],
                "zones": [z.model_dump(mode="json") for z in zones],
                "damage_es": row["damage_es"],
                "families": [f.value for f in parse_damage_es(row["damage_es"])],
                "seguridad": row["seguridad"],
                "high": _fold(row["seguridad"]) in HIGH_SEGURIDAD,
                "seen": [r.model_dump(mode="json") for r in row["seen"]],
                "seen_whole_video": row["seen_whole_video"],
            }
        )
    clean: list[CarZone] = []
    for segment in parsed.clean_claims_text:
        clean.extend(parse_zone_es(segment))
    if mirror:
        clean = [mirror_zone(z) for z in clean]
    return {
        "video": f"{car}.mp4",
        "vehicle": parsed.vehicle,
        "colour": parsed.colour,
        "route_es": parsed.route_es,
        "side_convention": "mirrored" if mirror else "vehicle",
        "overrides_applied": applied,
        "items": items,
        "clean_claims": [z.model_dump(mode="json") for z in _dedupe_zones(clean)],
    }


def load_overrides(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GtError(f"overrides file unreadable: {type(exc).__name__}") from None
    if not isinstance(data, dict):
        raise GtError("overrides file must be a JSON object keyed by car")
    return data


def build_ground_truth(dataset_dir: Path, overrides: Mapping[str, Any]) -> dict[str, Any]:
    cars: dict[str, Any] = {}
    for txt in sorted(dataset_dir.glob("*.txt")):
        try:
            parsed = parse_txt(txt.read_text(encoding="utf-8"))
            cars[txt.stem] = build_car(txt.stem, parsed, overrides.get(txt.stem))
        except (GtError, ValueError) as exc:  # ValueError covers pydantic validation of override zones
            raise GtError(f"{txt.name}: {type(exc).__name__}: {exc}") from None
    if not cars:
        raise GtError("no *.txt found")
    return {"schema": 1, "cars": cars}


def load_ground_truth(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GtError(f"ground truth unreadable: {type(exc).__name__}") from None
    if not isinstance(data, dict) or not isinstance(data.get("cars"), dict):
        raise GtError("ground truth has no 'cars' object")
    return data


def _zone_label(zone: Mapping[str, Any]) -> str:
    return f"{zone['part']}/{zone.get('side') or '-'}"


def review_table(gt: Mapping[str, Any]) -> str:
    """Human review: one line per row, ``car #n: zone_es -> parsed zones`` (``EMPTY`` when nothing parsed)."""
    out: list[str] = []
    for car, data in gt["cars"].items():
        for item in data["items"]:
            parsed = ", ".join(_zone_label(z) for z in item["zones"]) or "EMPTY"
            out.append(f"{car:10s} #{item['number']:<3d} {item['zone_es']}  ->  {parsed}")
    return "\n".join(out)


def find_file(dataset_dir: Path, name: str) -> Path:
    """First existing ``<dataset_dir>/name`` or ``data/l5/name``; else where it would be written (see below)."""
    for folder in (dataset_dir, FALLBACK_DIR):
        if (folder / name).is_file():
            return folder / name
    return write_path(dataset_dir, name)


def write_path(dataset_dir: Path, name: str) -> Path:
    """``<dataset_dir>/name`` when that folder is writable, else ``data/l5/name``."""
    return dataset_dir / name if os.access(dataset_dir, os.W_OK) else FALLBACK_DIR / name


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Build the L5 ground-truth JSON from RODI's txt tables.")
    p.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    p.add_argument(
        "--out",
        type=Path,
        default=None,
        help=f"default: {GT_FILENAME} in the dataset dir (data/l5 if read-only)",
    )
    p.add_argument(
        "--overrides",
        type=Path,
        default=None,
        help=f"default: {OVERRIDES_FILENAME} in the dataset dir, else data/l5",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    dataset_dir: Path = args.dataset_dir
    if not dataset_dir.is_dir():
        print(f"dataset folder not found: {dataset_dir} (nothing to build)")
        return 0
    out: Path = args.out or write_path(dataset_dir, GT_FILENAME)
    try:
        overrides = load_overrides(args.overrides or find_file(dataset_dir, OVERRIDES_FILENAME))
        gt = build_ground_truth(dataset_dir, overrides)
    except GtError as exc:
        print(f"cannot build ground truth: {exc}", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(gt, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(review_table(gt))
    counts = ", ".join(f"{car}={len(d['items'])}" for car, d in gt["cars"].items())
    print(f"wrote {out}: {counts}")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    raise SystemExit(main())
