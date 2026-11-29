"""Property, contract, and invariant tests for rodi.tread.measure (aggregator, L3 §7).

NOT duplicating tests already in test_stub.py:
  - empty-images path, sharp-no-coin, blurry-all, corrupt-bytes, mixed usable+blurry,
    source_files basenames, position passthrough.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from rodi.contracts import (
    Flag,
    FlagCode,
    Meta,
    Origin,
    Status,
    TreadResult,
    TreadZone,
    ZoneDepth,
)
from rodi.tread import measure_tread

# ---------------------------------------------------------------------------
# Shared fixture-file helpers
# ---------------------------------------------------------------------------


def _write_sharp_jpeg(path: Path, size: int = 1600) -> Path:
    """Sharp synthetic JPEG with alternating stripes (passes quality gate)."""
    img = np.full((size, size, 3), 128, dtype=np.uint8)
    img[:, ::20] = 30
    img[:, 10::20] = 200
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


def _write_blurry_jpeg(path: Path, size: int = 1600) -> Path:
    """Blurry JPEG that fails the quality gate with BLURRY flag."""
    img = np.full((size, size, 3), 128, dtype=np.uint8)
    img[:, ::20] = 30
    img[:, 10::20] = 200
    blurred = cv2.GaussianBlur(img, (51, 51), 15)
    cv2.imwrite(str(path), blurred, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


def _write_corrupt(path: Path) -> Path:
    """File with corrupt/non-image bytes."""
    path.write_bytes(b"not an image at all -- corrupt bytes for testing")
    return path


def _write_empty(path: Path) -> Path:
    """Zero-byte file."""
    path.write_bytes(b"")
    return path


# ---------------------------------------------------------------------------
# Module-scoped fixture pool for property tests (created once per session)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def fixture_pool(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Module-scoped pool of pre-written fixture files for hypothesis tests."""
    base = tmp_path_factory.mktemp("measure_prop_pool")
    pool: dict[str, Path] = {}
    pool["sharp"] = _write_sharp_jpeg(base / "sharp.jpg")
    pool["blurry"] = _write_blurry_jpeg(base / "blurry.jpg")
    pool["corrupt"] = _write_corrupt(base / "corrupt.jpg")
    pool["empty"] = _write_empty(base / "empty.jpg")
    pool["nonexistent"] = base / "nonexistent_does_not_exist.jpg"
    return pool


# ---------------------------------------------------------------------------
# 1. Pydantic round-trip (contract test)
# ---------------------------------------------------------------------------

# Shapes to exercise: empty images, sharp (gate passes, no coin), blurry, corrupt.
_ROUNDTRIP_SHAPES = [
    "empty_input",
    "sharp_no_coin",
    "blurry",
    "corrupt",
]


@pytest.fixture(scope="module")
def roundtrip_results(tmp_path_factory: pytest.TempPathFactory) -> dict[str, TreadResult]:
    """Produce TreadResult objects for each named input shape."""
    base = tmp_path_factory.mktemp("roundtrip")
    results: dict[str, TreadResult] = {}

    # empty input
    results["empty_input"] = measure_tread([], element_id="rt-empty")

    # sharp (passes gate, no coin → REFERENCE_NOT_FOUND)
    sharp = _write_sharp_jpeg(base / "sharp.jpg")
    results["sharp_no_coin"] = measure_tread([sharp], element_id="rt-sharp")

    # blurry
    blurry = _write_blurry_jpeg(base / "blurry.jpg")
    results["blurry"] = measure_tread([blurry], element_id="rt-blurry")

    # corrupt bytes
    corrupt = base / "corrupt.jpg"
    corrupt.write_bytes(b"not an image")
    results["corrupt"] = measure_tread([corrupt], element_id="rt-corrupt")

    return results


@pytest.mark.parametrize("shape", _ROUNDTRIP_SHAPES)
def test_tread_result_pydantic_roundtrip(shape: str, roundtrip_results: dict[str, TreadResult]) -> None:
    """Every TreadResult produced by measure_tread survives model_validate(model_dump()) unchanged."""
    result = roundtrip_results[shape]
    dumped = result.model_dump()
    reconstructed = TreadResult.model_validate(dumped)
    # Pydantic re-derives fields; compare the canonical dump
    assert result.model_dump() == reconstructed.model_dump(), (
        f"round-trip changed the model for shape={shape!r}"
    )


# ---------------------------------------------------------------------------
# 2. Property test with hypothesis
# ---------------------------------------------------------------------------


@pytest.mark.slow
@given(
    keys=st.lists(
        st.sampled_from(["sharp", "blurry", "corrupt", "empty", "nonexistent"]),
        min_size=0,
        max_size=5,
    )
)
@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_measure_tread_never_raises(keys: list[str], fixture_pool: dict[str, Path]) -> None:
    """measure_tread(any_combination_of_paths, element_id=...) never raises an exception.

    For every drawn list, the result is a valid TreadResult with a known Status.
    """
    paths = [fixture_pool[k] for k in keys]
    result = measure_tread(paths, element_id="prop-t")
    assert result.status in set(Status), f"unexpected status: {result.status!r}"
    # Must validate as a TreadResult (no Pydantic errors)
    TreadResult.model_validate(result.model_dump())


# ---------------------------------------------------------------------------
# 3. Invariants on TreadResult._derive (direct Pydantic construction)
# ---------------------------------------------------------------------------


def _make_ok_zone(zone: TreadZone, depth_mm: float = 5.0, u_mm: float = 0.3) -> ZoneDepth:
    """Construct a measured OK zone (u <= 0.5, no flags, no threshold crossing)."""
    return ZoneDepth(
        zone=zone,
        depth_mm=depth_mm,
        uncertainty_mm=u_mm,
        confidence=0.85,
        status=Status.OK,
        flags=[],
        category=None,
    )


def _make_low_conf_zone(zone: TreadZone) -> ZoneDepth:
    """LOW_CONFIDENCE zone (uncertainty > 0.5)."""
    return ZoneDepth(
        zone=zone,
        depth_mm=5.0,
        uncertainty_mm=0.8,
        confidence=0.60,
        status=Status.LOW_CONFIDENCE,
        flags=[],
        category=None,
    )


def _make_unmeasurable_zone(zone: TreadZone) -> ZoneDepth:
    """UNMEASURABLE zone (no depth)."""
    return ZoneDepth(
        zone=zone,
        depth_mm=None,
        uncertainty_mm=None,
        confidence=0.0,
        status=Status.UNMEASURABLE,
        flags=[Flag(code=FlagCode.REFERENCE_NOT_FOUND, message="no coin")],
        category=None,
    )


def _make_near_threshold_zone(zone: TreadZone) -> ZoneDepth:
    """Measured zone whose uncertainty interval crosses the 3.0 mm threshold."""
    # depth=3.1, u=0.2 → interval [2.9, 3.3] crosses 3.0 mm
    return ZoneDepth(
        zone=zone,
        depth_mm=3.1,
        uncertainty_mm=0.2,
        confidence=0.85,
        status=Status.LOW_CONFIDENCE,  # near_threshold => LOW_CONFIDENCE
        flags=[],
        category=None,
    )


def _base_tread_result(zones: list[ZoneDepth], *, needs_v: bool) -> TreadResult:
    """Build a TreadResult directly (at least one zone measured → LOW_CONFIDENCE or OK)."""
    any_measured = any(z.measured for z in zones)
    all_ok = all(z.status is Status.OK for z in zones)
    overall_status = Status.OK if (any_measured and all_ok) else Status.LOW_CONFIDENCE
    return TreadResult(
        element_id="inv-test",
        level=3,
        status=overall_status,
        confidence=0.75,
        needs_verification=needs_v,
        flags=[],
        reason=None,
        origin=Origin.AUTO,
        meta=Meta(method="test"),
        zones=zones,
        source_files=[],
    )


def test_derive_all_ok_zones_no_verification_needed() -> None:
    """When all three zones are OK and none near threshold, needs_verification may be False."""
    zones = [
        _make_ok_zone(TreadZone.INNER),
        _make_ok_zone(TreadZone.CENTRE),
        _make_ok_zone(TreadZone.OUTER),
    ]
    result = _base_tread_result(zones, needs_v=False)
    assert result.status is Status.OK
    assert result.needs_verification is False


def test_derive_low_confidence_zone_forces_needs_verification() -> None:
    """When any zone is LOW_CONFIDENCE, needs_verification=True must hold (contract invariant)."""
    zones = [
        _make_ok_zone(TreadZone.INNER),
        _make_low_conf_zone(TreadZone.CENTRE),
        _make_ok_zone(TreadZone.OUTER),
    ]
    # Pydantic _derive will raise ValidationError if needs_verification is False here
    with pytest.raises(ValidationError):
        _base_tread_result(zones, needs_v=False)

    # Correctly constructed with needs_v=True must succeed
    result = _base_tread_result(zones, needs_v=True)
    assert result.needs_verification is True


def test_derive_unmeasurable_zone_forces_needs_verification() -> None:
    """When any zone is UNMEASURABLE, needs_verification=True is enforced by _derive."""
    zones = [
        _make_ok_zone(TreadZone.INNER),
        _make_ok_zone(TreadZone.CENTRE),
        _make_unmeasurable_zone(TreadZone.OUTER),
    ]
    with pytest.raises(ValidationError):
        _base_tread_result(zones, needs_v=False)

    result = _base_tread_result(zones, needs_v=True)
    assert result.needs_verification is True


def test_derive_near_threshold_forces_needs_verification() -> None:
    """When a zone's uncertainty interval crosses a threshold, needs_verification=True."""
    zones = [
        _make_ok_zone(TreadZone.INNER),
        _make_near_threshold_zone(TreadZone.CENTRE),
        _make_ok_zone(TreadZone.OUTER),
    ]
    with pytest.raises(ValidationError):
        _base_tread_result(zones, needs_v=False)

    result = _base_tread_result(zones, needs_v=True)
    assert result.needs_verification is True


# ---------------------------------------------------------------------------
# 4. "All three zones present" invariant
# ---------------------------------------------------------------------------


def test_measure_tread_always_returns_three_zones(tmp_path: Path) -> None:
    """measure_tread always returns exactly 3 ZoneDepth entries in .zones, one per TreadZone."""
    sharp = _write_sharp_jpeg(tmp_path / "sharp_3zones.jpg")
    result = measure_tread([sharp], element_id="zones-test")

    assert len(result.zones) == 3, f"expected 3 zones, got {len(result.zones)}"
    zones_present = {z.zone for z in result.zones}
    assert zones_present == {TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER}, (
        f"zone set mismatch: {zones_present}"
    )


def test_measure_tread_zones_in_deterministic_order(tmp_path: Path) -> None:
    """Zones are in INNER, CENTRE, OUTER order (sorted by TreadResult._derive)."""
    sharp = _write_sharp_jpeg(tmp_path / "sharp_order.jpg")
    result = measure_tread([sharp], element_id="order-test")

    expected_order = [TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER]
    actual_order = [z.zone for z in result.zones]
    assert actual_order == expected_order, f"zone order wrong: {actual_order}"


# ---------------------------------------------------------------------------
# 5. Non-existent path doesn't raise; returns UNMEASURABLE + OBJECT_NOT_FOUND
# ---------------------------------------------------------------------------


def test_nonexistent_path_returns_unmeasurable() -> None:
    """Passing a non-existent path returns UNMEASURABLE, never raises."""
    path = Path("/nonexistent/x.jpg")
    result = measure_tread([path], element_id="nofile-test")
    assert result.status is Status.UNMEASURABLE


def test_nonexistent_path_has_object_not_found_flag() -> None:
    """OBJECT_NOT_FOUND flag is tagged with the filename of the missing file."""
    path = Path("/nonexistent/x.jpg")
    result = measure_tread([path], element_id="nofile-flag")
    codes = {f.code for f in result.flags}
    assert FlagCode.OBJECT_NOT_FOUND in codes, f"flags: {result.flags}"
    assert any(f.field == "x.jpg" for f in result.flags if f.code is FlagCode.OBJECT_NOT_FOUND), (
        f"no OBJECT_NOT_FOUND flag with field='x.jpg': {result.flags}"
    )


# ---------------------------------------------------------------------------
# 6. Multi-photo aggregator: best-confidence voting + METHODS_DISAGREE
# ---------------------------------------------------------------------------


def _measured(zone: TreadZone, depth_mm: float, u_mm: float = 0.3, confidence: float = 0.85) -> ZoneDepth:
    return ZoneDepth(
        zone=zone,
        depth_mm=depth_mm,
        uncertainty_mm=u_mm,
        confidence=confidence,
        status=Status.OK,
        flags=[],
        category=None,
    )


def test_combine_measured_zone_single_item_passthrough() -> None:
    """One measurement returns itself unchanged."""
    from rodi.tread.measure import _combine_measured_zone

    only = _measured(TreadZone.CENTRE, 5.0, u_mm=0.2, confidence=0.9)
    out = _combine_measured_zone(TreadZone.CENTRE, [only])
    assert out is only


def test_combine_measured_zone_picks_highest_confidence() -> None:
    """With multiple agreeing shots, the highest-confidence depth wins."""
    from rodi.tread.measure import _combine_measured_zone

    low_conf = _measured(TreadZone.INNER, 5.1, u_mm=1.8, confidence=0.2)
    high_conf = _measured(TreadZone.INNER, 5.0, u_mm=0.1, confidence=0.95)
    out = _combine_measured_zone(TreadZone.INNER, [low_conf, high_conf])
    assert out.depth_mm == high_conf.depth_mm
    assert out.confidence == pytest.approx(high_conf.confidence)


def test_combine_measured_zone_wide_spread_adds_disagree_flag() -> None:
    """Depth spread > 1.0 mm raises METHODS_DISAGREE and downgrades to LOW_CONFIDENCE."""
    from rodi.tread.measure import _combine_measured_zone

    a = _measured(TreadZone.OUTER, 4.5, u_mm=0.2, confidence=0.9)
    b = _measured(TreadZone.OUTER, 8.0, u_mm=0.2, confidence=0.7)
    out = _combine_measured_zone(TreadZone.OUTER, [a, b])
    assert out.depth_mm == a.depth_mm
    codes = {f.code for f in out.flags}
    assert FlagCode.METHODS_DISAGREE in codes
    assert out.status is Status.LOW_CONFIDENCE


def test_combine_measured_zone_agreement_keeps_ok_status() -> None:
    """Depth spread <= 1.0 mm: no METHODS_DISAGREE, OK status preserved."""
    from rodi.tread.measure import _combine_measured_zone

    a = _measured(TreadZone.CENTRE, 4.9, u_mm=0.2, confidence=0.8)
    b = _measured(TreadZone.CENTRE, 5.3, u_mm=0.2, confidence=0.9)
    out = _combine_measured_zone(TreadZone.CENTRE, [a, b])
    assert out.status is Status.OK
    assert not any(f.code is FlagCode.METHODS_DISAGREE for f in out.flags)


# ---------------------------------------------------------------------------
# 7. zone_hint overrides image-thirds coin→zone assignment
# ---------------------------------------------------------------------------


def test_zone_hint_unmeasurable_zones_filled_when_no_coin(tmp_path: Path) -> None:
    """With zone_hint=INNER on a sharp-no-coin image, INNER gets REFERENCE_NOT_FOUND
    (from the global-fallback path) and the other zones are filled with
    "no images covered this zone" placeholders. No image-thirds leakage: INNER
    receives the signal regardless of the coin's x-position."""
    sharp = _write_sharp_jpeg(tmp_path / "sharp_hint.jpg")
    result = measure_tread([sharp], element_id="hint-nocoin", zone_hint=TreadZone.INNER)
    zones = {z.zone: z for z in result.zones}
    # All three zones present, all unmeasurable (no coin in a striped synthetic).
    for z in (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER):
        assert zones[z].status is Status.UNMEASURABLE
