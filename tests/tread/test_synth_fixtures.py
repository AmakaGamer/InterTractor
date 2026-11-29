"""Sanity tests for the synthetic fixture generator (tests/fixtures/tread/synth.py).

Does NOT test the coin detector or depth estimator — those land with stages 2 and 6.
This file only verifies that the generator itself produces well-formed, deterministic
output that future stage tests can rely on.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from tests.fixtures.tread.synth import (
    _COIN_DIAMETER_MM,
    _COIN_RIM_MM,
    _GROOVE_DEPTHS_MM,
    _GROOVE_SIZE_PX,
    _GROOVE_WIDTH_PX,
    _GROOVE_X,
    _MM_PER_PX,
    CoinInGrooveSpec,
    generate_coin_in_groove,
    write_fixture_set,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

EXPECTED_PNG_COUNT = 10
EXPECTED_JSON_COUNT = 10

VALID_TYPES = {"coin_on_white", "coin_in_groove"}

COW_REQUIRED_KEYS = {"type", "seed", "size_px", "cx_px", "cy_px", "a_px", "b_px", "theta_rad"}
CIG_REQUIRED_KEYS = {
    "type",
    "seed",
    "size_px",
    "groove_depth_mm",
    "coin_rim_mm",
    "coin_diameter_mm",
    "mm_per_px",
    "groove_x",
    "groove_width_px",
    "rib_top_y_px",
    "visible_band_px",
    "coin_a_px",
    "coin_b_px",
    "coin_cx",
    "coin_cy",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_write_fixture_set_produces_correct_file_counts(tmp_path: Path) -> None:
    """write_fixture_set must write exactly 10 PNGs and 10 JSON sidecars."""
    write_fixture_set(tmp_path)
    pngs = list(tmp_path.glob("*.png"))
    jsons = list(tmp_path.glob("*.truth.json"))
    assert len(pngs) == EXPECTED_PNG_COUNT, f"Expected {EXPECTED_PNG_COUNT} PNGs, got {len(pngs)}"
    assert len(jsons) == EXPECTED_JSON_COUNT, f"Expected {EXPECTED_JSON_COUNT} JSONs, got {len(jsons)}"


def test_each_png_decodes_to_correct_shape(tmp_path: Path) -> None:
    """Every PNG must decode to a BGR uint8 array of the expected square size."""
    write_fixture_set(tmp_path)
    for png_path in sorted(tmp_path.glob("*.png")):
        img = cv2.imread(str(png_path))
        assert img is not None, f"cv2.imread returned None for {png_path.name}"
        assert img.dtype == np.uint8, f"{png_path.name}: expected uint8, got {img.dtype}"
        assert img.ndim == 3 and img.shape[2] == 3, f"{png_path.name}: expected HxWx3, got {img.shape}"
        h, w = img.shape[:2]
        assert h == w, f"{png_path.name}: image is not square ({h}x{w})"


def test_each_json_has_valid_type_and_required_keys(tmp_path: Path) -> None:
    """Every JSON sidecar must have 'type' in the allowed set and all required keys."""
    write_fixture_set(tmp_path)
    for json_path in sorted(tmp_path.glob("*.truth.json")):
        data = json.loads(json_path.read_text(encoding="utf-8"))
        assert "type" in data, f"{json_path.name}: missing 'type' key"
        assert data["type"] in VALID_TYPES, f"{json_path.name}: unexpected type {data['type']!r}"
        if data["type"] == "coin_on_white":
            missing = COW_REQUIRED_KEYS - set(data)
            assert not missing, f"{json_path.name}: missing keys {missing}"
        else:
            missing = CIG_REQUIRED_KEYS - set(data)
            assert not missing, f"{json_path.name}: missing keys {missing}"


def test_write_fixture_set_is_deterministic(tmp_path: Path) -> None:
    """Re-running write_fixture_set on a fresh directory produces byte-identical files."""
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"

    write_fixture_set(dir_a)
    write_fixture_set(dir_b)

    files_a = sorted(dir_a.iterdir())
    files_b = sorted(dir_b.iterdir())

    assert [f.name for f in files_a] == [f.name for f in files_b], "File lists differ between runs"

    for fa, fb in zip(files_a, files_b, strict=True):
        sha_a = _sha256(fa)
        sha_b = _sha256(fb)
        assert sha_a == sha_b, (
            f"Non-deterministic output: {fa.name} differs between runs\n  run A: {sha_a}\n  run B: {sha_b}"
        )


@pytest.mark.parametrize("depth_mm", _GROOVE_DEPTHS_MM)
def test_groove_is_darker_than_tread(depth_mm: float) -> None:
    """Mean luma inside the groove column must be lower than mean luma outside (sanity)."""
    seed = 10 + int(depth_mm * 10)
    spec = CoinInGrooveSpec(
        seed=seed,
        size_px=_GROOVE_SIZE_PX,
        groove_x=_GROOVE_X,
        groove_width_px=_GROOVE_WIDTH_PX,
        groove_depth_mm=depth_mm,
        coin_rim_mm=_COIN_RIM_MM,
        coin_diameter_mm=_COIN_DIAMETER_MM,
        mm_per_px=_MM_PER_PX,
    )
    img = generate_coin_in_groove(spec)

    # Compute luma (Y channel from BGR)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    gx = _GROOVE_X
    gw = _GROOVE_WIDTH_PX

    groove_col = gray[:, gx : gx + gw]
    # Outside: left side only (right side may be near image edge depending on params)
    outside_col = gray[:, :gx] if gx > 0 else gray[:, gx + gw :]

    mean_groove = float(groove_col.mean())
    mean_outside = float(outside_col.mean())

    assert mean_groove < mean_outside, (
        f"depth={depth_mm}mm: groove mean luma {mean_groove:.1f} is not less than "
        f"outside mean luma {mean_outside:.1f} — groove should be darker"
    )
