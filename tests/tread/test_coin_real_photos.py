"""Real-photo smoke tests for the coin detector.

Skipped when data/own/tread/coin_examples/ is absent (the folder is
gitignored and holds our self-collected dataset). When present, the test
asserts the detector locks onto the gold 1-euro coin in at least 12 of 17
phone photos: a "measured" hit is a top-ranked detection with semi-major
axis >= 120 px in the original frame. The threshold is a product of the
coin-detector v2 experiment (2026-11-29, docs/experiments/l3.md): all 17
photos currently satisfy it with gold-fraction >= 0.4.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import pytest

from rodi.tread.coin import detect_coins
from rodi.tread.preprocess import preprocess

REAL_PHOTOS_DIR = Path(__file__).resolve().parents[2] / "data" / "own" / "tread" / "coin_examples"

# Minimum semi-major axis (in the ORIGINAL frame, px) for a detection to count
# as a plausible 1-euro coin (not a bolt or stud). Tuned on the dataset: the
# true coin consistently fits in the 200-300 px range on 4284-short images.
_MIN_COIN_A_PX: int = 120

# Minimum share of real photos the detector must lock onto. Current baseline
# is 17/17; a floor of 12/17 leaves headroom for noisier future captures
# without silently regressing the detector.
_MIN_HITS: int = 12


pytestmark = pytest.mark.data


def _real_photos() -> list[Path]:
    if not REAL_PHOTOS_DIR.is_dir():
        return []
    return sorted(REAL_PHOTOS_DIR.glob("*.jpg"))


@pytest.mark.skipif(not _real_photos(), reason="coin_examples dataset absent (gitignored)")
def test_detector_locks_onto_coin_on_majority_of_real_photos() -> None:
    """At least 12/17 real coin_examples: top detection is plausibly the 1-euro coin."""
    photos = _real_photos()
    assert len(photos) >= _MIN_HITS, f"dataset too small to assert >= {_MIN_HITS} hits (have {len(photos)})"

    hits = 0
    failures: list[str] = []
    for path in photos:
        pre = preprocess(path)
        detections = detect_coins(pre.bgr)
        if detections and detections[0].ellipse.a_px >= _MIN_COIN_A_PX:
            hits += 1
        else:
            top_a = detections[0].ellipse.a_px if detections else None
            failures.append(f"{path.name}: top_a_px={top_a}")

    assert hits >= _MIN_HITS, (
        f"Only {hits}/{len(photos)} real photos produced a plausible coin detection; "
        f"wanted >= {_MIN_HITS}. Failures: {failures}"
    )


@pytest.mark.skipif(not _real_photos(), reason="coin_examples dataset absent (gitignored)")
def test_detector_runs_in_reasonable_time_on_one_photo() -> None:
    """Sanity: one 4284x5712 photo should process in < 2 s on a laptop CPU."""
    import time

    path = _real_photos()[0]
    bgr = cv2.imread(str(path))
    assert bgr is not None, f"could not decode {path.name}"
    start = time.perf_counter()
    detect_coins(bgr)
    elapsed = time.perf_counter() - start
    assert elapsed < 2.0, f"detect_coins took {elapsed:.2f}s (expected < 2s)"
