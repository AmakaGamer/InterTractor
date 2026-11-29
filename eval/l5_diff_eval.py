"""Check-in vs check-out eval on our own paired walk-around videos (L5 extra, D-021).

Layout (gitignored, our own videos only)::

    data/own/walkaround_pairs/
      car1/checkin.mp4  car1/checkout.mp4
      car1/new_damages.txt   # one planted damage per line, RODI Spanish zone vocabulary, '#' = comment
                             # e.g. "Puerta delantera derecha"; an empty file = nothing changed

Usage (repo root, venv active)::

    python eval/l5_diff_eval.py data/own/walkaround_pairs --dry-run    # validate, no model calls
    python eval/l5_diff_eval.py data/own/walkaround_pairs --out /tmp/pairs

A real run analyses 2 videos per car (~15-26 vision calls each; cached afterwards). Metrics: planted-damage
recall (a planted line is found when some "new" item has a compatible zone, one item per line) and false "new"
claims (new items matching no planted line), split into hedged (flagged not-verifiable/pending) and asserted.
This is an eval, not a unit test; console output is counts only (no frames, no plates).
Exit codes: 0 ok, 2 bad input (missing videos/labels, unparseable zone line, nothing to run).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:  # `python eval/...` puts eval/, not the repo root, on sys.path
    sys.path.insert(0, str(REPO_ROOT))

from rodi.contracts import CarZone, DamageItem, InspectionKind, WalkaroundDiff, WalkaroundResult  # noqa: E402
from rodi.damage.diff import compare_walkarounds  # noqa: E402
from rodi.damage.zones import parse_zone_es, parts_compatible, sides_compatible  # noqa: E402
from rodi.scoring import VIDEO_EXTS, safe_id  # noqa: E402

LABELS_NAME = "new_damages.txt"
HEDGE_KEYS = ("new_in_zone_not_confirmed_clean_at_check_in", "new_pending_verification")

Analyser = Callable[..., WalkaroundResult]


class PairError(ValueError):
    """A pair folder is incomplete or its labels cannot be parsed (exit code 2)."""


@dataclass(frozen=True)
class Pair:
    name: str
    check_in: Path
    check_out: Path
    planted: tuple[tuple[CarZone, ...], ...]  # one entry per planted damage (a line may name several zones)


@dataclass(frozen=True)
class PairScore:
    name: str
    comparable: bool
    n_planted: int
    found: int
    false_new_hedged: int
    false_new_asserted: int
    n_matched: int


def _video(folder: Path, stem: str) -> Path:
    found = sorted(p for p in folder.iterdir() if p.stem.lower() == stem and p.suffix.lower() in VIDEO_EXTS)
    if not found:
        raise PairError(f"{folder.name}: no {stem} video")
    return found[0]


def parse_labels(text: str, *, name: str) -> tuple[tuple[CarZone, ...], ...]:
    """One planted damage per non-comment line; a line the zone parser cannot map is an error, never skipped."""
    planted: list[tuple[CarZone, ...]] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        zones = parse_zone_es(line)
        if not zones:
            raise PairError(
                f"{name}/{LABELS_NAME} line {number}: zone not recognised (use RODI Spanish names)"
            )
        planted.append(tuple(zones))
    return tuple(planted)


def load_pairs(root: Path) -> list[Pair]:
    """Every sub-folder of ``root`` that holds videos, sorted by name; raises PairError on the first bad one."""
    pairs: list[Pair] = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if not any(f.suffix.lower() in VIDEO_EXTS for f in folder.iterdir()):
            continue
        labels = folder / LABELS_NAME
        if not labels.is_file():
            raise PairError(f"{folder.name}: missing {LABELS_NAME} (empty file = nothing changed)")
        planted = parse_labels(labels.read_text(encoding="utf-8"), name=folder.name)
        pairs.append(Pair(folder.name, _video(folder, "checkin"), _video(folder, "checkout"), planted))
    return pairs


def _compatible(item: DamageItem, zones: Sequence[CarZone]) -> bool:
    return any(
        parts_compatible(item.zone.part, z.part) and sides_compatible(item.zone.side, z.side) for z in zones
    )


def score_pair(
    name: str, diff: WalkaroundDiff, check_out: WalkaroundResult, planted: Sequence[Sequence[CarZone]]
) -> PairScore:
    """Planted recall and false "new" claims for one pair; each new item can satisfy one planted line only."""
    comparable = diff.meta.extra.get("comparable") is True
    by_id = {d.damage_id: d for d in check_out.damages}
    new_items = [by_id[i] for i in diff.new_damage_ids if i in by_id]
    used: set[str] = set()
    found = 0
    for zones in planted:
        hit = next((d for d in new_items if d.damage_id not in used and _compatible(d, zones)), None)
        if hit is not None:
            used.add(hit.damage_id)
            found += 1
    hedged_ids = {i for key in HEDGE_KEYS for i in str(diff.meta.extra.get(key) or "").split(",") if i}
    false_new = [d for d in new_items if d.damage_id not in used]
    hedged = sum(d.damage_id in hedged_ids for d in false_new)
    return PairScore(
        name=name,
        comparable=comparable,
        n_planted=len(planted),
        found=found if comparable else 0,
        false_new_hedged=hedged,
        false_new_asserted=len(false_new) - hedged,
        n_matched=len(diff.matched),
    )


def run_pair(pair: Pair, analyse: Analyser, out_dir: Path | None) -> PairScore:
    """Analyse both videos (never raises: the analyser returns failed results), diff, score; optional JSON dump."""
    check_in = analyse(
        pair.check_in, element_id=safe_id(f"{pair.name}_checkin"), kind=InspectionKind.CHECK_IN
    )
    check_out = analyse(
        pair.check_out, element_id=safe_id(f"{pair.name}_checkout"), kind=InspectionKind.CHECK_OUT
    )
    diff = compare_walkarounds(check_in, check_out)
    if out_dir is not None:
        folder = out_dir / safe_id(pair.name)
        folder.mkdir(parents=True, exist_ok=True)
        for label, model in (("checkin", check_in), ("checkout", check_out), ("diff", diff)):
            (folder / f"{label}.json").write_text(model.model_dump_json(indent=2), encoding="utf-8")
    return score_pair(pair.name, diff, check_out, pair.planted)


def summary_lines(scores: Sequence[PairScore]) -> list[str]:
    """Per-pair lines plus totals and a row ready for docs/experiments/l5.md."""
    lines = [
        f"{s.name}: planted {s.found}/{s.n_planted}, false new asserted {s.false_new_asserted} / hedged "
        f"{s.false_new_hedged}, matched {s.n_matched}" + ("" if s.comparable else "  (NOT COMPARABLE)")
        for s in scores
    ]
    planted = sum(s.n_planted for s in scores)
    found = sum(s.found for s in scores)
    asserted = sum(s.false_new_asserted for s in scores)
    hedged = sum(s.false_new_hedged for s in scores)
    recall = f"{found / planted:.2f}" if planted else "n/a"
    lines.append(
        f"TOTAL pairs={len(scores)} planted recall {recall} ({found}/{planted}), false new {asserted} asserted / {hedged} hedged"
    )
    lines.append(
        f"| (date) | l5-diff | (fill) | pairs={len(scores)}; walkaround_diff_v1 | planted recall {recall} "
        f"| false new asserted {asserted}, hedged {hedged} | (fill) |"
    )
    return lines


def _default_analyser() -> Analyser:
    from rodi.services import get_services

    services = get_services()
    if "analyse_walkaround" in services.mocked:
        raise PairError("analyse_walkaround is mocked: refusing to score mock output")
    return services.analyse_walkaround


def main(argv: Sequence[str] | None = None, *, analyse: Analyser | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("root", type=Path, help="folder with one sub-folder per car pair")
    parser.add_argument("--dry-run", action="store_true", help="validate folders and labels; no model calls")
    parser.add_argument(
        "--out", type=Path, default=None, help="write checkin/checkout/diff JSON per pair here"
    )
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print("error: folder not found", file=sys.stderr)
        return 2
    try:
        pairs = load_pairs(args.root)
        if not pairs:
            raise PairError("no pair folders with videos found")
        if args.dry_run:
            print(
                f"ok: {len(pairs)} pairs, {sum(len(p.planted) for p in pairs)} planted damages (no calls made)"
            )
            return 0
        analyser = analyse or _default_analyser()
    except PairError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"analysing {2 * len(pairs)} videos (vision API calls unless cached)", file=sys.stderr)
    scores = [run_pair(p, analyser, args.out) for p in pairs]
    print("\n".join(summary_lines(scores)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
