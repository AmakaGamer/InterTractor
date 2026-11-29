"""L5 check-in/check-out diff calibration on semi-synthetic pairs (plan A-l5-diff-calib, steps C1-C4). Only ``reshoot`` can spend.

Usage (repo root, venv active)::

    python eval/l5_diff_calib.py halves --split tune             # cache-only split-half replay -> data/l5/diff_calib/halves/
    python eval/l5_diff_calib.py score --pairs base:base --split tune
    python eval/l5_diff_calib.py score --pairs h0:h1 --split tune --set MIN_MATCH_SIMILARITY=0.5

    python eval/l5_diff_calib.py make-reversed --split all       # 0 calls: time-reversed copies of the videos
    python eval/l5_diff_calib.py reshoot --split tune --max-live-calls 60   # LIVE: analyse the reversed videos

Result sets (``--pairs A:B``): ``base`` = ``<pred-dir>/<car>.json`` (saved engine output), ``h0`` / ``h1`` = the
even/odd selected-frame halves written by ``halves``, ``rv`` = the reversed-video re-analysis written by ``reshoot``
(timestamps already mapped back ``t -> D - t``). ``A:A`` is one pair per car (the same result as check-in and
check-out); ``A:B`` with A != B scores both directions. Modes (``--modes``):

- ``selfpair``: two analyses of the SAME unchanged car, so every "new" item is false by construction;
- ``plant``: remove from the check-in every item matching one ground-truth row, then the check-out item(s) for that
  row must come out "new" (rows with no check-out item are ``engine_miss``, excluded from the rate);
- ``transplant``: add one real item of another car (from ``base``) to the check-out; it must come out "new";
- ``cross``: check-in and check-out of DIFFERENT cars; any match is a chance match (absorption risk).

Prints counts, rates and Wilson 95 % intervals only (no plates, frames or RODI text). Exit codes: 0 ok (also when
the dataset is absent), 1 reshoot stopped by its sanity rule, 2 bad input / nothing to score.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import math
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import permutations
from pathlib import Path
from typing import Any, Final

REPO_ROOT = Path(__file__).resolve().parent.parent
for _path in (REPO_ROOT, Path(__file__).resolve().parent):  # `python eval/...py` puts only eval/ on sys.path
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import l5_eval  # noqa: E402
import l5_gt  # noqa: E402

import rodi.damage.diff as diff_module  # noqa: E402
from rodi.contracts import CarPart, DamageItem, InspectionKind, Status, WalkaroundResult  # noqa: E402
from rodi.damage.diff import compare_walkarounds, damage_similarity  # noqa: E402
from rodi.errors import ExternalServiceError  # noqa: E402

logger = logging.getLogger("l5_diff_calib")

# ------------------------------------------------------------------------------------------ constants

DEFAULT_PRED_DIR: Final = l5_eval.DEFAULT_RUN_DIR
CALIB_DIR: Final = REPO_ROOT / "data" / "l5" / "diff_calib"
HALVES_DIR: Final = CALIB_DIR / "halves"
DEFAULT_GT_PATH: Final = REPO_ROOT / "data" / "l5" / l5_gt.GT_FILENAME
BASE_SET: Final = "base"
HALF_SETS: Final = ("h0", "h1")  # selected-frame index parity (even / odd)
REVERSED_SET: Final = "rv"  # independent re-detection of the time-reversed video, timestamps mapped back
REVERSED_DIR: Final = CALIB_DIR / "reversed"
RESHOOT_DIR: Final = CALIB_DIR / "reshoot"
SET_NAMES: Final = (BASE_SET, *HALF_SETS, REVERSED_SET)
MODES: Final = ("selfpair", "plant", "transplant", "cross")
# Constants of rodi.damage.diff that ``--set`` may override (every scalar weight/threshold; METHOD and the
# family table are deliberately not overridable).
OVERRIDABLE: Final = (
    "MIN_MATCH_SIMILARITY",
    "NEIGHBOUR_PART_FACTOR",
    "UNCERTAIN_SIDE_FACTOR",
    "RELATED_FAMILY_FACTOR",
    "DIAGRAM_SCALE",
    "AMBIGUITY_MARGIN",
)
NEW_NOT_CLEAN_KEY: Final = "new_in_zone_not_confirmed_clean_at_check_in"
WILSON_Z: Final = 1.96  # two-sided 95 % normal quantile
PLANT_GROUPS: Final[Mapping[str, frozenset[CarPart]]] = {
    "bumper": frozenset({CarPart.FRONT_BUMPER, CarPart.REAR_BUMPER}),
    "door": frozenset({CarPart.FRONT_DOOR, CarPart.REAR_DOOR}),
    "wing": frozenset({CarPart.FRONT_WING, CarPart.REAR_WING}),
    "wheel": frozenset({CarPart.FRONT_WHEEL, CarPart.REAR_WHEEL}),
}
OTHER_GROUP: Final = "other"
VERIFY_SCHEMA: Final = (
    "VerifyRead"  # the only schema allowed to miss the cache in `halves` (-> pending items)
)
TRANSPLANT_NUMBER: Final = 99  # DamageItem.number given to transplanted items (ids are prefixed "T")
REVERSE_JPEG_QUALITY: Final = (
    95  # in-memory frame buffer of make-reversed (limits generation loss; own choice)
)
REVERSE_FOURCC: Final = "mp4v"  # codec of the reversed copy (OpenCV-writable everywhere)
# Reshoot order: bea first as the cheap sanity probe, then by rising cost (plan C4); unknown cars go last.
RESHOOT_ORDER: Final = ("bea", "angel", "sergi", "jordi", "elisenda")
PROBE_CAR: Final = "bea"
PROBE_OK_STATUSES: Final = (Status.OK, Status.LOW_CONFIDENCE)
PROBE_ITEM_RATIO: Final = (
    0.5,
    2.0,
)  # reversed item count must lie within these multiples of the base count (plan C4)
# Below this base count a ratio is noise (1 vs 3 items is a normal re-shoot difference): allow an absolute slack
# instead (guess, set after bea's probe: base 1, reversed 3, status ok).
PROBE_MIN_BASE_FOR_RATIO: Final = 2
PROBE_ABS_SLACK: Final = 3


class CalibError(ValueError):
    """Bad arguments or missing/unusable inputs (exit code 2)."""


# ------------------------------------------------------------------------------------------ parsing and sets


def parse_overrides(specs: Sequence[str]) -> dict[str, float]:
    """``NAME=VALUE`` strings -> dict; unknown name, non-numeric or non-positive value raises ``CalibError``."""
    out: dict[str, float] = {}
    for spec in specs:
        name, sep, raw = spec.partition("=")
        if not sep or name not in OVERRIDABLE:
            raise CalibError(f"--set expects NAME=VALUE with NAME in {', '.join(OVERRIDABLE)}")
        try:
            value = float(raw)
        except ValueError:
            raise CalibError(f"--set {name}: not a number") from None
        if not math.isfinite(value) or value <= 0.0:
            raise CalibError(f"--set {name}: must be a finite number > 0")
        out[name] = value
    return out


@contextlib.contextmanager
def overridden(values: Mapping[str, float]) -> Iterator[None]:
    """Temporarily set constants of ``rodi.damage.diff``; always restored."""
    saved = {name: getattr(diff_module, name) for name in values}
    try:
        for name, value in values.items():
            setattr(diff_module, name, value)
        yield
    finally:
        for name, value in saved.items():
            setattr(diff_module, name, value)


def parse_pairs(text: str) -> list[tuple[str, str]]:
    """``"base:base,h0:h1"`` -> directed (check-in set, check-out set) pairs (A != B yields both directions)."""
    pairs: list[tuple[str, str]] = []
    for chunk in (c.strip() for c in text.split(",") if c.strip()):
        a, sep, b = chunk.partition(":")
        if not sep or a not in SET_NAMES or b not in SET_NAMES:
            raise CalibError(f"--pairs expects A:B with A,B in {', '.join(SET_NAMES)} (got {chunk!r})")
        for pair in ((a, b),) if a == b else ((a, b), (b, a)):
            if pair not in pairs:
                pairs.append(pair)
    if not pairs:
        raise CalibError("--pairs is empty")
    return pairs


def set_path(name: str, car: str, pred_dir: Path, halves_dir: Path) -> Path:
    if name == BASE_SET:
        return pred_dir / f"{car}.json"
    if name == REVERSED_SET:
        return halves_dir.parent / RESHOOT_DIR.name / f"{car}.json"
    return halves_dir / f"{car}_{name}.json"


def load_set(name: str, cars: Sequence[str], pred_dir: Path, halves_dir: Path) -> dict[str, WalkaroundResult]:
    """Load one result set for ``cars``; a missing or unreadable file raises ``CalibError``."""
    out: dict[str, WalkaroundResult] = {}
    for car in cars:
        path = set_path(name, car, pred_dir, halves_dir)
        if not path.is_file():
            raise CalibError(f"missing result file for set {name!r}, car {car!r}: {path.name}")
        try:
            out[car] = l5_eval.load_result(path)
        except l5_eval.EvalInputError as exc:
            raise CalibError(str(exc)) from None
    return out


# ------------------------------------------------------------------------------------------ statistics


def wilson(successes: int, total: int) -> tuple[float, float] | None:
    """Wilson 95 % interval of a rate; ``None`` for an empty sample (no made-up interval)."""
    if total <= 0:
        return None
    p = successes / total
    denom = 1.0 + WILSON_Z**2 / total
    centre = (p + WILSON_Z**2 / (2 * total)) / denom
    half = WILSON_Z * math.sqrt(p * (1 - p) / total + WILSON_Z**2 / (4 * total**2)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def fmt_rate(successes: int, total: int) -> str:
    """``k/n (0.xxx, CI [lo, hi])`` or ``k/n (n/a)`` when the denominator is zero."""
    interval = wilson(successes, total)
    if interval is None:
        return f"{successes}/{total} (n/a)"
    return f"{successes}/{total} ({successes / total:.3f}, CI [{interval[0]:.2f}, {interval[1]:.2f}])"


# ------------------------------------------------------------------------------------------ scoring core


def _csv(text: object) -> set[str]:
    return {part for part in str(text or "").split(",") if part}


def score_selfpair(check_in: WalkaroundResult, check_out: WalkaroundResult) -> Counter[str]:
    """Diff of two analyses of one unchanged car; every new item is false. Counts only."""
    diff = compare_walkarounds(check_in, check_out)
    counts: Counter[str] = Counter()
    if not diff.meta.extra.get("comparable", False):
        counts["not_comparable"] = 1
        return counts
    by_out = {d.damage_id: d for d in check_out.damages}
    gone = [d for d in check_in.damages if d.damage_id in set(diff.not_seen_damage_ids)]
    unconfirmed = _csv(diff.meta.extra.get(NEW_NOT_CLEAN_KEY))
    new = [by_out[i] for i in diff.new_damage_ids if i in by_out]
    counts["pairs"] = 1
    counts["n_out"] = len(check_out.damages)
    counts["false_new"] = len(new)
    counts["strong"] = sum(1 for d in new if d.damage_id not in unconfirmed)
    counts["fixable"] = sum(1 for n in new if any(damage_similarity(g, n) > 0.0 for g in gone))
    counts["false_not_seen"] = len(gone)
    counts["ambiguous"] = len(_csv(diff.meta.extra.get("ambiguous_matches")))
    counts["matched"] = len(diff.matched)
    return counts


def _hit_ids(result: WalkaroundResult, gt: l5_eval.GtItem) -> set[str]:
    return {
        d.damage_id
        for d in result.damages
        if l5_eval.edge_key(d, gt, strict=False, side_agnostic=False) is not None
    }


def part_group(gt: l5_eval.GtItem) -> str:
    """Coarse part group of a GT row (its first zone); unknown parts -> ``other``."""
    part = gt.zones[0].part if gt.zones else None
    return next((name for name, parts in PLANT_GROUPS.items() if part in parts), OTHER_GROUP)


def score_plant(
    check_in: WalkaroundResult, check_out: WalkaroundResult, gts: Sequence[l5_eval.GtItem]
) -> Counter[str]:
    """Plant recall: per GT row with a check-out item, drop its check-in items, expect the check-out one "new"."""
    counts: Counter[str] = Counter()
    for gt in gts:
        out_ids = _hit_ids(check_out, gt)
        if not out_ids:
            counts["engine_miss"] += 1
            continue
        planted = check_in.model_copy(
            update={"damages": [d for d in check_in.damages if d.damage_id not in _hit_ids(check_in, gt)]}
        )
        diff = compare_walkarounds(planted, check_out)
        if not diff.meta.extra.get("comparable", False):
            counts["not_comparable"] += 1
            continue
        group = part_group(gt)
        counts["plants"] += 1
        counts[f"plants:{group}"] += 1
        if out_ids & set(diff.new_damage_ids):
            counts["found"] += 1
            counts[f"found:{group}"] += 1
    return counts


def transplant_item(item: DamageItem) -> DamageItem:
    """Copy of a real item with a fresh id, so it cannot collide with check-out ids."""
    return item.model_copy(update={"damage_id": "T" + item.damage_id, "number": TRANSPLANT_NUMBER})


def score_transplant(
    check_in: WalkaroundResult, check_out: WalkaroundResult, donors: Sequence[DamageItem]
) -> Counter[str]:
    """Transplant recall: each donor item appended to the check-out must be reported "new"."""
    counts: Counter[str] = Counter()
    for donor in donors:
        item = transplant_item(donor)
        diff = compare_walkarounds(
            check_in, check_out.model_copy(update={"damages": [*check_out.damages, item]})
        )
        if not diff.meta.extra.get("comparable", False):
            counts["not_comparable"] += 1
            continue
        counts["transplants"] += 1
        counts["found"] += item.damage_id in diff.new_damage_ids
    return counts


def score_cross(check_in: WalkaroundResult, check_out: WalkaroundResult) -> Counter[str]:
    """Chance matches between two different cars: matched / min(n_in, n_out)."""
    diff = compare_walkarounds(check_in, check_out)
    counts: Counter[str] = Counter()
    if not diff.meta.extra.get("comparable", False):
        counts["not_comparable"] = 1
        return counts
    counts["pairs"] = 1
    counts["matched"] = len(diff.matched)
    counts["denominator"] = min(len(check_in.damages), len(check_out.damages))
    return counts


# ------------------------------------------------------------------------------------------ score command


@dataclass(frozen=True)
class ScoreRequest:
    cars: tuple[str, ...]
    pairs: tuple[tuple[str, str], ...]
    modes: tuple[str, ...]
    pred_dir: Path
    halves_dir: Path


def run_modes(
    gt: Mapping[str, Any], request: ScoreRequest, overrides: Mapping[str, float]
) -> dict[str, Counter[str]]:
    """Totals per mode over all requested directed pairs, with the constants overridden for the whole run."""
    needed = {name for pair in request.pairs for name in pair}
    sets = {n: load_set(n, request.cars, request.pred_dir, request.halves_dir) for n in sorted(needed)}
    base = sets.get(BASE_SET) or (
        load_set(BASE_SET, request.cars, request.pred_dir, request.halves_dir)
        if "transplant" in request.modes
        else {}
    )
    totals = {mode: Counter[str]() for mode in request.modes}
    with overridden(overrides):
        for a, b in request.pairs:
            for car in request.cars:
                cin, cout = sets[a][car], sets[b][car]
                if "selfpair" in request.modes:
                    totals["selfpair"] += score_selfpair(cin, cout)
                if "plant" in request.modes:
                    gts = l5_eval.gt_items_for(car, gt["cars"][car])
                    totals["plant"] += score_plant(cin, cout, gts)
                if "transplant" in request.modes:
                    donors = [d for other in request.cars if other != car for d in base[other].damages]
                    totals["transplant"] += score_transplant(cin, cout, donors)
            if "cross" in request.modes:
                for x, y in permutations(request.cars, 2):
                    totals["cross"] += score_cross(sets[a][x], sets[b][y])
    return totals


def format_totals(totals: Mapping[str, Counter[str]]) -> list[str]:
    """Counts-only report lines, one block per mode (stable order)."""
    lines: list[str] = []
    if "selfpair" in totals:
        c = totals["selfpair"]
        lines.append(
            f"selfpair: pairs {c['pairs']} (not comparable {c['not_comparable']}); "
            f"false_new {fmt_rate(c['false_new'], c['n_out'])}; strong {c['strong']}; fixable {c['fixable']}; "
            f"false_not_seen {c['false_not_seen']}; ambiguous {c['ambiguous']}; matched {c['matched']}"
        )
    if "plant" in totals:
        c = totals["plant"]
        groups = [*PLANT_GROUPS, OTHER_GROUP]
        by_group = ", ".join(f"{g} {c[f'found:{g}']}/{c[f'plants:{g}']}" for g in groups if c[f"plants:{g}"])
        lines.append(
            f"plant: found {fmt_rate(c['found'], c['plants'])}; engine_miss {c['engine_miss']}; "
            f"not comparable {c['not_comparable']}; by group: {by_group or 'none'}"
        )
    if "transplant" in totals:
        c = totals["transplant"]
        lines.append(
            f"transplant: found {fmt_rate(c['found'], c['transplants'])}; not comparable {c['not_comparable']}"
        )
    if "cross" in totals:
        c = totals["cross"]
        lines.append(
            f"cross: chance_match {fmt_rate(c['matched'], c['denominator'])}; pairs {c['pairs']}; "
            f"not comparable {c['not_comparable']}"
        )
    return lines


def _load_gt(gt_path: Path) -> dict[str, Any]:
    if not gt_path.is_file():
        raise CalibError(f"ground truth not found: {gt_path.name} (run python eval/l5_gt.py first)")
    try:
        gt: dict[str, Any] = l5_gt.load_ground_truth(gt_path)
        return gt
    except (l5_gt.GtError, ValueError, KeyError) as exc:
        raise CalibError(f"ground truth unreadable ({type(exc).__name__})") from None


def _select_cars(gt: Mapping[str, Any], split: str, raw_cars: str) -> list[str]:
    only = [c.strip() for c in raw_cars.split(",") if c.strip()]
    try:
        cars: list[str] = l5_eval.select_cars(gt, split, only)
    except l5_eval.EvalInputError as exc:
        raise CalibError(str(exc)) from None
    if not cars:
        raise CalibError("no cars in this split")
    return cars


def cmd_score(args: argparse.Namespace) -> int:
    modes = tuple(m.strip() for m in args.modes.split(",") if m.strip())
    bad = [m for m in modes if m not in MODES]
    if bad or not modes:
        raise CalibError(f"--modes expects a subset of {', '.join(MODES)}")
    overrides = parse_overrides(args.set)
    pairs = parse_pairs(args.pairs)
    gt = _load_gt(args.gt)
    cars = _select_cars(gt, args.split, args.cars)
    request = ScoreRequest(tuple(cars), tuple(pairs), modes, args.pred_dir, args.halves_dir)
    totals = run_modes(gt, request, overrides)
    sets_text = ",".join(f"{a}:{b}" for a, b in pairs)
    shown = ", ".join(f"{k}={v:g}" for k, v in sorted(overrides.items())) or "defaults"
    print(f"score split={args.split} cars={len(cars)} directed_pairs={sets_text} constants: {shown}")
    for line in format_totals(totals):
        print(line)
    return 0


# ------------------------------------------------------------------------------------------ halves command


@contextlib.contextmanager
def frame_parity_filter(state: dict[str, int]) -> Iterator[None]:
    """Eval-side patch of ``walkaround._run_detect``: keep only reads whose frame index has ``state['parity']``."""
    import rodi.damage.walkaround as walk

    original = walk._run_detect

    def halved(ctx: Any, plan: Any, survey: Any) -> Any:
        detection = original(ctx, plan, survey)
        detection.reads = {i: r for i, r in detection.reads.items() if i % 2 == state["parity"]}
        return detection

    walk._run_detect = halved
    try:
        yield
    finally:
        walk._run_detect = original


@contextlib.contextmanager
def count_unanswered_by_schema() -> Iterator[Counter[str]]:
    """Count, per schema, outermost ``generate_structured`` calls that no provider answered.

    A primary-provider cache miss that the cached fallback provider answers (as in ``eval/l5_eval.py``) is NOT
    counted: only calls whose every provider failed (inside ``cache_only_mode``: all missed) are.
    """
    from rodi.llm import CachedVisionClient, FallbackVisionClient

    classes = (CachedVisionClient, FallbackVisionClient)
    originals = {cls: cls.generate_structured for cls in classes}
    unanswered: Counter[str] = Counter()
    depth = [0]

    def wrap(inner: Callable[..., Any]) -> Callable[..., Any]:
        def tracked(self: Any, *args: Any, **kwargs: Any) -> Any:
            depth[0] += 1
            try:
                return inner(self, *args, **kwargs)
            except l5_eval.ExternalServiceError:
                if depth[0] == 1:
                    unanswered[getattr(kwargs.get("schema"), "__name__", "?")] += 1
                raise
            finally:
                depth[0] -= 1

        return tracked

    for cls in classes:
        cls.generate_structured = wrap(originals[cls])  # type: ignore[method-assign]
    try:
        yield unanswered
    finally:
        for cls in classes:
            cls.generate_structured = originals[cls]  # type: ignore[method-assign]


def run_halves(
    gt: Mapping[str, Any],
    cars: Sequence[str],
    dataset_dir: Path,
    out_dir: Path,
    analyse: Callable[..., WalkaroundResult] | None = None,
) -> tuple[int, Counter[str]]:
    """Cache-only replay of both frame-parity halves of each car. Aborts (``CalibError``) on any non-Verify miss.

    Returns (files written, unanswered calls per schema). Live calls are impossible (no ``allow_miss``).
    """
    if analyse is None:
        from rodi.damage.walkaround import analyse_video

        analyse = analyse_video
    out_dir.mkdir(parents=True, exist_ok=True)
    state = {"parity": 0}
    written = 0
    with (
        l5_eval.cache_only_mode() as stats,
        count_unanswered_by_schema() as by_schema,
        frame_parity_filter(state),
    ):
        for car in cars:
            video = dataset_dir / gt["cars"][car]["video"]
            if not video.is_file():
                raise CalibError(f"video not found for car {car!r}")
            for parity in range(len(HALF_SETS)):
                state["parity"] = parity
                result = analyse(video, element_id=f"{car}_h{parity}", kind=InspectionKind.CHECK_IN)
                blocking = {k: v for k, v in by_schema.items() if k != VERIFY_SCHEMA}
                if blocking:
                    raise CalibError(
                        f"unanswered call outside {VERIFY_SCHEMA}: {dict(sorted(blocking.items()))}"
                    )
                (out_dir / f"{car}_h{parity}.json").write_text(
                    result.model_dump_json() + "\n", encoding="utf-8"
                )
                written += 1
                print(
                    f"{car} h{parity}: {result.status.value} items {len(result.damages)} "
                    f"clean {len(result.clean_zones)}"
                )
    if stats["live"]:  # unreachable by construction; fail loudly if the guard is ever bypassed
        raise CalibError(f"unexpected live calls: {stats['live']}")
    return written, by_schema


def cmd_halves(args: argparse.Namespace) -> int:
    if not args.dataset_dir.is_dir():
        print(f"dataset folder not found: {args.dataset_dir} (nothing to replay)")
        return 0
    gt = _load_gt(args.gt)
    cars = _select_cars(gt, args.split, args.cars)
    written, by_schema = run_halves(gt, cars, args.dataset_dir, args.out_dir)
    misses = ", ".join(f"{k} {v}" for k, v in sorted(by_schema.items())) or "none"
    print(f"halves: {written} files -> {args.out_dir} live=0; unanswered by schema: {misses}")
    return 0


# ------------------------------------------------------------------------------------------ make-reversed (C3)


def reversed_path(car: str, reversed_dir: Path) -> Path:
    return reversed_dir / f"{car}.mp4"


def reverse_video(source: Path, target: Path) -> tuple[int, int]:
    """Write a time-reversed copy (same fps and size); frames are JPEG-buffered in memory.

    Returns (source frames read, frames written). Unreadable/empty video or unwritable target -> ``CalibError``.
    """
    import cv2

    cap = cv2.VideoCapture(str(source))
    try:
        if not cap.isOpened():
            raise CalibError("source video is not readable")
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        buffered: list[bytes] = []
        size: tuple[int, int] | None = None
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            size = size or (int(frame.shape[1]), int(frame.shape[0]))
            done, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, REVERSE_JPEG_QUALITY])
            if not done:
                raise CalibError("a frame could not be buffered")
            buffered.append(bytes(buf.tobytes()))
    finally:
        cap.release()
    if not buffered or size is None or not math.isfinite(fps) or fps <= 0.0:
        raise CalibError("source video has no frames or an invalid frame rate")
    import numpy as np

    target.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(target), cv2.VideoWriter.fourcc(*REVERSE_FOURCC), fps, size)
    if not writer.isOpened():
        raise CalibError("reversed video could not be opened for writing")
    try:
        for jpeg in reversed(buffered):
            decoded = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
            if decoded is None:
                raise CalibError("a buffered frame could not be decoded")
            writer.write(decoded)
    finally:
        writer.release()
    return len(buffered), len(buffered)


def count_frames(path: Path) -> int:
    import cv2

    cap = cv2.VideoCapture(str(path))
    try:
        return int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) if cap.isOpened() else 0
    finally:
        cap.release()


def run_make_reversed(
    gt: Mapping[str, Any], cars: Sequence[str], dataset_dir: Path, out_dir: Path
) -> list[tuple[str, int, int, int]]:
    """Reverse each car's video and check it is still analysable. Returns (car, source frames, reversed frames,
    selected frames); frame counts must agree within +-1 and ``select_frames`` must keep enough frames."""
    from rodi.damage.frames import select_frames
    from rodi.errors import InputQualityError

    rows: list[tuple[str, int, int, int]] = []
    for car in cars:
        source = dataset_dir / gt["cars"][car]["video"]
        if not source.is_file():
            raise CalibError(f"video not found for car {car!r}")
        target = reversed_path(car, out_dir)
        reverse_video(source, target)
        n_source, n_reversed = count_frames(source), count_frames(target)
        if abs(n_source - n_reversed) > 1:
            raise CalibError(f"{car}: reversed frame count {n_reversed} differs from source {n_source}")
        try:
            selected = len(select_frames(target).frames)
        except InputQualityError as exc:
            raise CalibError(f"{car}: reversed video is not analysable ({str(exc)[:80]})") from None
        rows.append((car, n_source, n_reversed, selected))
    return rows


def cmd_make_reversed(args: argparse.Namespace) -> int:
    if not args.dataset_dir.is_dir():
        print(f"dataset folder not found: {args.dataset_dir} (nothing to reverse)")
        return 0
    gt = _load_gt(args.gt)
    cars = _select_cars(gt, args.split, args.cars)
    rows = run_make_reversed(gt, cars, args.dataset_dir, args.out_dir)
    for car, n_source, n_reversed, selected in rows:
        print(f"{car}: source frames {n_source} reversed {n_reversed} selected {selected}")
    print(f"make-reversed: {len(rows)} files -> {args.out_dir} live=0")
    return 0


# ------------------------------------------------------------------------------------------ reshoot (C4)


def unreverse_result(result: WalkaroundResult, duration_s: float) -> WalkaroundResult:
    """Map every timestamp of a reversed-video analysis back to the source timeline: ``t -> D - t``.

    Ranges swap ends; values are clamped into ``[0, D]`` (the engine widens ranges slightly past the ends).
    """
    if not math.isfinite(duration_s) or duration_s <= 0.0:
        raise CalibError("duration must be a positive finite number of seconds")

    def back(t_s: float) -> float:
        return min(max(duration_s - t_s, 0.0), duration_s)

    def item(d: DamageItem) -> DamageItem:
        seen = [type(r)(start_s=back(r.end_s), end_s=back(r.start_s)) for r in d.seen]
        evidence = [e.model_copy(update={"timestamp_s": back(e.timestamp_s)}) for e in d.evidence]
        return d.model_copy(update={"seen": seen, "evidence": evidence})

    hero = result.hero_frame
    return result.model_copy(
        update={
            "damages": [item(d) for d in result.damages],
            "hero_frame": None
            if hero is None
            else hero.model_copy(update={"timestamp_s": back(hero.timestamp_s)}),
        }
    )


class LiveBudgetExceeded(ExternalServiceError):
    """The next live call would exceed ``--max-live-calls``; raised BEFORE the call is made."""


@contextlib.contextmanager
def live_call_guard(max_live: int) -> Iterator[Counter[str]]:
    """Count every provider request (``CachedVisionClient._request`` is the single funnel, reached only after a
    cache miss; corrective retries count too) and raise ``LiveBudgetExceeded`` before the ``max_live + 1``-th.
    Yields counters ``live`` and ``refused``. Transient-error retries inside one request are not counted."""
    from rodi.llm import CachedVisionClient

    original = CachedVisionClient._request
    stats: Counter[str] = Counter()

    def guarded(self: Any, *args: Any, **kwargs: Any) -> Any:
        if stats["live"] >= max_live:
            stats["refused"] += 1
            raise LiveBudgetExceeded("live-call budget exhausted")
        stats["live"] += 1
        return original(self, *args, **kwargs)

    CachedVisionClient._request = guarded  # type: ignore[method-assign]
    try:
        yield stats
    finally:
        CachedVisionClient._request = original  # type: ignore[method-assign]


def reshoot_order(cars: Sequence[str]) -> list[str]:
    """Probe car first, then rising cost; cars outside the known order keep their given order at the end."""
    known = [c for c in RESHOOT_ORDER if c in cars]
    return known + [c for c in cars if c not in RESHOOT_ORDER]


def answering_models(result: WalkaroundResult) -> frozenset[str]:
    """Every model id that answered a call of ``result`` (``meta.model`` plus ``extra.models``)."""
    ids = {m.strip() for m in str(result.meta.extra.get("models") or "").split(",") if m.strip()}
    if result.meta.model:
        ids.add(result.meta.model)
    return frozenset(ids)


def same_models(base: WalkaroundResult, fresh: WalkaroundResult) -> bool:
    """True when the re-shoot was read by the base's main model and by no model the base never used.

    A base read partly by a fallback model (one cached answer) still compares with a re-shoot read by the main model only.
    """
    fresh_ids = answering_models(fresh)
    return fresh.meta.model == base.meta.model and bool(fresh_ids) and fresh_ids <= answering_models(base)


def probe_failure(base: WalkaroundResult, fresh: WalkaroundResult) -> str | None:
    """Sanity rule for the first re-shoot: status ok/low_confidence; item count within 0.5-2x base (absolute slack for tiny bases)."""
    if fresh.status not in PROBE_OK_STATUSES:
        return f"status {fresh.status.value}"
    low, high = PROBE_ITEM_RATIO
    n_base, n_fresh = len(base.damages), len(fresh.damages)
    if n_base < PROBE_MIN_BASE_FOR_RATIO:
        if abs(n_fresh - n_base) > PROBE_ABS_SLACK:
            return f"items {n_fresh} differ from base {n_base} by more than {PROBE_ABS_SLACK}"
    elif not (low * n_base <= n_fresh <= high * n_base):
        return f"items {n_fresh} outside {low}-{high}x base {n_base}"
    return None


@dataclass
class ReshootOutcome:
    done: list[str]
    skipped: list[str]
    stopped: str | None  # reason the run stopped early (None = completed)
    live: int


def run_reshoot(
    cars: Sequence[str],
    *,
    base_dir: Path,
    reversed_dir: Path,
    out_dir: Path,
    max_live: int,
    analyse: Callable[..., WalkaroundResult] | None = None,
) -> ReshootOutcome:
    """Analyse the reversed videos live under a global call guard; save timestamp-mapped results.

    A car is skipped when ``spent + its base call count`` would exceed ``max_live``. The run stops (results already
    saved are kept) when the guard refuses a call, the model ids differ from the base results, or the probe car
    fails the sanity rule. Every network attempt (also failed ones) counts as one call.
    """
    if max_live < 0:
        raise CalibError("--max-live-calls must be >= 0")
    base = load_set(BASE_SET, cars, base_dir, out_dir)
    for car in cars:
        if not reversed_path(car, reversed_dir).is_file():
            raise CalibError(f"reversed video missing for {car!r} (run make-reversed first)")
    if analyse is None:
        from rodi.services import get_services

        services = get_services(use_mocks=False)
        if "analyse_walkaround" in services.mocked:
            raise CalibError("no real walk-around engine available (analyse_walkaround is still mocked)")
        analyse = services.analyse_walkaround
    out_dir.mkdir(parents=True, exist_ok=True)
    outcome = ReshootOutcome([], [], None, 0)
    with live_call_guard(max_live) as stats:
        for car in reshoot_order(cars):
            estimate = int(base[car].meta.extra.get("llm_calls") or 0)
            if stats["live"] + estimate > max_live:
                outcome.skipped.append(car)
                continue
            result = analyse(
                reversed_path(car, reversed_dir), element_id=f"{car}_rv", kind=InspectionKind.CHECK_OUT
            )
            outcome.live = stats["live"]
            if stats["refused"]:
                outcome.stopped = f"{car}: live-call guard refused a call at {stats['live']}/{max_live}"
                break
            if not same_models(base[car], result):
                (out_dir / f"{car}.rejected.json").write_text(
                    result.model_dump_json() + "\n", encoding="utf-8"
                )
                outcome.stopped = f"{car}: model ids differ from the base results"
                break
            duration_s = result.video.duration_s if result.video else 0.0
            mapped = unreverse_result(result, duration_s) if result.damages or result.hero_frame else result
            (out_dir / f"{car}.json").write_text(mapped.model_dump_json() + "\n", encoding="utf-8")
            outcome.done.append(car)
            reason = probe_failure(base[car], result) if car == PROBE_CAR else None
            if reason:
                outcome.stopped = f"probe {car}: {reason}"
                break
    return outcome


def cmd_reshoot(args: argparse.Namespace) -> int:
    gt = _load_gt(args.gt)
    cars = _select_cars(gt, args.split, args.cars)
    try:
        outcome = run_reshoot(
            cars,
            base_dir=args.pred_dir,
            reversed_dir=args.reversed_dir,
            out_dir=args.out_dir,
            max_live=args.max_live_calls,
        )
    except ExternalServiceError as exc:  # engine/provider setup failure outside the per-car guard
        raise CalibError(f"{type(exc).__name__}") from None
    print(
        f"reshoot: done {','.join(outcome.done) or 'none'}; skipped (budget) {','.join(outcome.skipped) or 'none'}; "
        f"live {outcome.live} <= {args.max_live_calls}"
    )
    if outcome.stopped:
        print(f"reshoot stopped: {outcome.stopped}", file=sys.stderr)
        return 1
    return 0


# ------------------------------------------------------------------------------------------ CLI


def _non_negative_int(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return value


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="L5 diff calibration on semi-synthetic pairs (0 live calls).")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--split", choices=l5_eval.SPLITS, default="tune")
        sp.add_argument("--cars", default="", metavar="A,B", help="only these cars (must belong to --split)")
        sp.add_argument("--gt", type=Path, default=DEFAULT_GT_PATH, help="ground_truth.json")

    score = sub.add_parser("score", help="selfpair / plant / transplant / cross scores on saved results")
    common(score)
    score.add_argument("--pairs", default="base:base", help="A:B[,A:B] over sets base,h0,h1")
    score.add_argument("--modes", default=",".join(MODES), help=f"subset of {','.join(MODES)}")
    score.add_argument(
        "--set", action="append", default=[], metavar="NAME=VALUE", help="override a diff constant"
    )
    score.add_argument("--pred-dir", type=Path, default=DEFAULT_PRED_DIR, help="folder of base <car>.json")
    score.add_argument("--halves-dir", type=Path, default=HALVES_DIR)
    score.set_defaults(func=cmd_score)

    halves = sub.add_parser("halves", help="cache-only split-half replay (writes <car>_h0/h1.json)")
    common(halves)
    halves.add_argument("--dataset-dir", type=Path, default=l5_gt.DEFAULT_DATASET_DIR)
    halves.add_argument("--out-dir", type=Path, default=HALVES_DIR)
    halves.set_defaults(func=cmd_halves)

    rev = sub.add_parser("make-reversed", help="write time-reversed copies of the videos (0 calls)")
    common(rev)
    rev.add_argument("--dataset-dir", type=Path, default=l5_gt.DEFAULT_DATASET_DIR)
    rev.add_argument("--out-dir", type=Path, default=REVERSED_DIR)
    rev.set_defaults(func=cmd_make_reversed)

    shoot = sub.add_parser("reshoot", help="LIVE: analyse the reversed videos under a hard call cap")
    common(shoot)
    shoot.add_argument(
        "--max-live-calls", type=_non_negative_int, required=True, help="hard cap on network calls (all cars)"
    )
    shoot.add_argument("--pred-dir", type=Path, default=DEFAULT_PRED_DIR, help="folder of base <car>.json")
    shoot.add_argument("--reversed-dir", type=Path, default=REVERSED_DIR)
    shoot.add_argument("--out-dir", type=Path, default=RESHOOT_DIR)
    shoot.set_defaults(func=cmd_reshoot)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as exc:  # argparse exits 2 on bad arguments; report it as a return code
        return exc.code if isinstance(exc.code, int) else 2
    try:
        return int(args.func(args))
    except CalibError as exc:
        print(f"cannot calibrate: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    raise SystemExit(main())
