"""Write a ``labels.csv`` skeleton for the sidewall photos in a folder (docs/sidewall-capture.md).

Usage (repo root, venv active)::

    python eval/l1l2_labels_template.py data/own/sidewall            # writes data/own/sidewall/labels.csv
    python eval/l1l2_labels_template.py data/own/sidewall --force    # overwrite an existing labels.csv

Fills only what the file layout tells: ``file``, ``tyre_id``, ``shot``, ``split`` (per tyre, every third tyre
``held``), ``distance`` / ``light`` / ``notes`` hints from the shot name. Every label cell (size, DOT, markings...)
stays blank for the human to read from the physical tyre: never filled from a model. Accepted layouts:

- one folder per tyre: ``t07/size.jpg``, ``t07/dot.jpg``, ``t07/both.jpg`` (+ optional ``torch``, ``far``, ``bad``)
- flat files: ``t07_size_1.jpg``

Exit codes: 0 written, 2 bad folder / no photos / labels.csv exists without ``--force``.
It reads file names only (no image is opened) and prints counts, never paths outside the folder.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:  # `python eval/...` puts eval/, not the repo root, on sys.path
    sys.path.insert(0, str(REPO_ROOT))

from rodi.scoring import IMAGE_EXTS  # noqa: E402

COLUMNS: tuple[str, ...] = (
    "file",
    "tyre_id",
    "split",
    "shot",
    "size_text",
    "vehicle_class",
    "width_mm",
    "aspect_ratio",
    "construction",
    "rim_in",
    "load_index",
    "load_index_dual",
    "speed_symbol",
    "markings",
    "dot_text",
    "dot_week",
    "dot_year",
    "light",
    "distance",
    "sidewall_side",
    "device",
    "notes",
)
HELD_EVERY = 3  # every third tyre (sorted by id) goes to `held`: ~2/3 dev, 1/3 held (capture protocol)

# shot name in the file -> (shot column, distance hint, light hint, notes hint)
_SHOT_HINTS: dict[str, tuple[str, str, str, str]] = {
    "size": ("size", "near", "", ""),
    "dot": ("dot", "near", "", ""),
    "both": ("both", "mid", "", ""),
    "wide": ("wide", "mid", "", ""),
    "torch": ("both", "near", "torch_grazing", ""),
    "far": ("wide", "far", "", ""),
    "bad": ("both", "", "", "deliberately bad shot"),
}
_FLAT = re.compile(r"^(?P<tyre>[A-Za-z0-9-]+)_(?P<shot>[A-Za-z]+)(?:_\d+)?$")
_FOLDER_SHOT = re.compile(r"^(?P<shot>[A-Za-z]+)(?:[_-]?\d+)?$")


@dataclass(frozen=True)
class Photo:
    file: str  # path relative to the labels.csv folder, forward slashes
    tyre_id: str
    shot_name: str  # as written in the file name, lower case


def find_photos(root: Path) -> list[Photo]:
    """Photos under ``root`` (one level of tyre folders, or flat), sorted by tyre then file name."""
    photos: list[Photo] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTS:
            continue
        rel = path.relative_to(root)
        photo = _photo(rel)
        if photo is not None:
            photos.append(photo)
    return sorted(photos, key=lambda p: (p.tyre_id, p.file))


def _photo(rel: Path) -> Photo | None:
    if len(rel.parts) == 2:  # t07/size.jpg
        match = _FOLDER_SHOT.match(rel.stem)
        shot = match["shot"].lower() if match else rel.stem.lower()
        return Photo(rel.as_posix(), rel.parts[0], shot)
    if len(rel.parts) == 1:  # t07_size_1.jpg
        match = _FLAT.match(rel.stem)
        if match is None:
            return None
        return Photo(rel.as_posix(), match["tyre"], match["shot"].lower())
    return None


def rows(photos: Sequence[Photo]) -> list[dict[str, str]]:
    """One skeleton row per photo; label cells blank. Unknown shot names get a ``notes`` reminder."""
    tyres = sorted({p.tyre_id for p in photos})
    split = {t: "held" if i % HELD_EVERY == HELD_EVERY - 1 else "dev" for i, t in enumerate(tyres)}
    out: list[dict[str, str]] = []
    for p in photos:
        row = dict.fromkeys(COLUMNS, "")
        row.update(file=p.file, tyre_id=p.tyre_id, split=split[p.tyre_id])
        hint = _SHOT_HINTS.get(p.shot_name)
        if hint is None:
            row["notes"] = f"unknown shot '{p.shot_name}': set shot to size|dot|both|wide"
        else:
            row["shot"], row["distance"], row["light"], row["notes"] = hint
        out.append(row)
    return out


def write_csv(path: Path, table: Sequence[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(COLUMNS))
        writer.writeheader()
        writer.writerows(table)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("folder", type=Path, help="folder with the sidewall photos (labels.csv goes here)")
    parser.add_argument("--force", action="store_true", help="overwrite an existing labels.csv")
    args = parser.parse_args(argv)
    root: Path = args.folder
    if not root.is_dir():
        print("error: folder not found", file=sys.stderr)
        return 2
    target = root / "labels.csv"
    if target.exists() and not args.force:
        print("error: labels.csv already exists (use --force to overwrite it)", file=sys.stderr)
        return 2
    photos = find_photos(root)
    if not photos:
        print("error: no photos found (expected t07/size.jpg or t07_size_1.jpg)", file=sys.stderr)
        return 2
    table = rows(photos)
    write_csv(target, table)
    n_tyres = len({r["tyre_id"] for r in table})
    n_held = len({r["tyre_id"] for r in table if r["split"] == "held"})
    unknown = sum(r["shot"] == "" for r in table)
    print(
        f"wrote labels.csv: {len(table)} photos, {n_tyres} tyres ({n_held} held), {unknown} unknown shot names"
    )
    if n_tyres < 15:
        print(f"warning: {n_tyres} tyres; the capture protocol asks for at least 15", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
