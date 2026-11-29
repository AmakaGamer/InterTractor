"""Per-photo zone tags for L3 (D-044): ``zones=`` kwarg, filename suffix, image-thirds guess."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from rodi.contracts import FlagCode, Status, TreadResult, TreadZone, ZoneDepth
from rodi.tread import measure as measure_mod
from rodi.tread.measure import measure_tread
from rodi.tread.types import COIN_EUR2, CoinSpec
from rodi.tread.zones import parse_zone, zone_from_filename

_GUESSED_ZONE = TreadZone.CENTRE  # where the fake places a coin when it gets no hint


def _write_sharp_jpeg(path: Path, size: int = 1600) -> Path:
    """Sharp synthetic JPEG with alternating stripes (passes the quality gate)."""
    img = np.full((size, size, 3), 128, dtype=np.uint8)
    img[:, ::20] = 30
    img[:, 10::20] = 200
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


def _ok_zone(zone: TreadZone, depth_mm: float) -> ZoneDepth:
    return ZoneDepth(zone=zone, depth_mm=depth_mm, uncertainty_mm=0.3, confidence=0.85, status=Status.OK)


@pytest.fixture
def fake_pipeline(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, TreadZone | None, CoinSpec]]:
    """Replace stages 1-6: each image measures one zone (its hint, or the guess) at a depth set by its name."""
    calls: list[tuple[str, TreadZone | None, CoinSpec]] = []
    depth_by_name = {"a": 2.0, "b": 5.0, "c": 7.0}

    def fake(
        path: Path, coin_spec: CoinSpec, zone_hint: TreadZone | None = None
    ) -> dict[TreadZone, ZoneDepth | None]:
        calls.append((path.name, zone_hint, coin_spec))
        zone = zone_hint if zone_hint is not None else _GUESSED_ZONE
        out: dict[TreadZone, ZoneDepth | None] = dict.fromkeys(TreadZone)
        out[zone] = _ok_zone(zone, depth_by_name.get(path.stem.split("_")[0], 4.5))
        return out

    monkeypatch.setattr(measure_mod, "_process_one_image", fake)
    return calls


def _photos(tmp_path: Path, *names: str) -> list[Path]:
    return [_write_sharp_jpeg(tmp_path / n) for n in names]


def _by_zone(result: TreadResult) -> dict[TreadZone, ZoneDepth]:
    return {z.zone: z for z in result.zones}


# --- parse_zone / zone_from_filename -------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("inner", TreadZone.INNER),
        (" Centre ", TreadZone.CENTRE),
        ("center", TreadZone.CENTRE),
        ("mid", TreadZone.CENTRE),
        ("OUT", TreadZone.OUTER),
        (TreadZone.OUTER, TreadZone.OUTER),
        ("left", None),
        ("", None),
        (None, None),
        (3, None),
    ],
)
def test_parse_zone_accepts_known_spellings_only(raw: object, expected: TreadZone | None) -> None:
    assert parse_zone(raw) is expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("FL_inner.jpg", TreadZone.INNER),
        ("FL-centre.png", TreadZone.CENTRE),
        ("front_left-outer.jpg", TreadZone.OUTER),
        ("FL_1.jpg", None),
        ("FL_a.jpg", None),
        ("inner.jpg", TreadZone.INNER),  # canonical test-set layout l3/<tyre>/inner.jpg
        ("Exterior.JPG", TreadZone.OUTER),
        ("tyre_inner_02.jpg", None),  # zone must be the last token
    ],
)
def test_zone_from_filename_reads_last_suffix(name: str, expected: TreadZone | None) -> None:
    assert zone_from_filename(Path(name)) is expected


# --- measure_tread routing ------------------------------------------------------------


def test_zones_kwarg_routes_each_photo_to_its_zone(tmp_path: Path, fake_pipeline: list) -> None:
    paths = _photos(tmp_path, "a.jpg", "b.jpg", "c.jpg")
    result = measure_tread(paths, element_id="t", zones=[TreadZone.INNER, "centre", TreadZone.OUTER])
    zones = _by_zone(result)
    assert [h for _, h, _ in fake_pipeline] == [TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER]
    assert (
        zones[TreadZone.INNER].depth_mm,
        zones[TreadZone.CENTRE].depth_mm,
        zones[TreadZone.OUTER].depth_mm,
    ) == (
        2.0,
        5.0,
        7.0,
    )
    assert result.status is Status.OK


def test_filename_suffix_used_when_no_zones_given(tmp_path: Path, fake_pipeline: list) -> None:
    paths = _photos(tmp_path, "a_outer.jpg", "b_inner.jpg", "c_mid.jpg")
    result = measure_tread(paths, element_id="t")
    zones = _by_zone(result)
    assert zones[TreadZone.OUTER].depth_mm == 2.0
    assert zones[TreadZone.INNER].depth_mm == 5.0
    assert zones[TreadZone.CENTRE].depth_mm == 7.0
    assert result.status is Status.OK


def test_zones_kwarg_wins_over_filename_suffix(tmp_path: Path, fake_pipeline: list) -> None:
    paths = _photos(tmp_path, "a_outer.jpg")
    measure_tread(paths, element_id="t", zones=[TreadZone.INNER])
    assert fake_pipeline[0][1] is TreadZone.INNER


def test_untagged_photo_is_guessed_and_low_confidence(tmp_path: Path, fake_pipeline: list) -> None:
    paths = _photos(tmp_path, "b_1.jpg")
    result = measure_tread(paths, element_id="t")
    guessed = _by_zone(result)[_GUESSED_ZONE]
    assert fake_pipeline[0][1] is None
    assert guessed.status is Status.LOW_CONFIDENCE
    assert any(f.field == "zone" for f in guessed.flags)
    assert result.needs_verification


def test_several_untagged_photos_stay_low_confidence_after_combining(
    tmp_path: Path, fake_pipeline: list
) -> None:
    # Three untagged photos all land on the guessed zone. The combiner picks
    # the best per-photo candidate; it must not re-derive the status back to OK
    # just because the uncertainty is low -- the zone itself was guessed.
    paths = _photos(tmp_path, "a_1.jpg", "b_2.jpg", "c_3.jpg")
    result = measure_tread(paths, element_id="t")
    guessed = _by_zone(result)[_GUESSED_ZONE]
    assert guessed.measured
    assert guessed.status is Status.LOW_CONFIDENCE
    assert any(f.field == "zone" for f in guessed.flags)


def test_wrong_length_zones_are_ignored_with_flag(tmp_path: Path, fake_pipeline: list) -> None:
    paths = _photos(tmp_path, "a_inner.jpg", "b.jpg")
    result = measure_tread(paths, element_id="t", zones=[TreadZone.OUTER])
    # Ignored as a whole: the first photo falls back to its filename, the second is guessed.
    assert [h for _, h, _ in fake_pipeline] == [TreadZone.INNER, None]
    assert any(f.code is FlagCode.OTHER and f.field == "zones" for f in result.flags)


def test_garbage_zone_entry_falls_back_to_filename(tmp_path: Path, fake_pipeline: list) -> None:
    paths = _photos(tmp_path, "a_outer.jpg", "b.jpg")
    measure_tread(paths, element_id="t", zones=["sideways", None])  # type: ignore[list-item]
    assert [h for _, h, _ in fake_pipeline] == [TreadZone.OUTER, None]


def test_default_coin_is_the_protocol_eur2(tmp_path: Path, fake_pipeline: list) -> None:
    measure_tread(_photos(tmp_path, "a_inner.jpg"), element_id="t")
    assert fake_pipeline[0][2] == COIN_EUR2


def test_zones_with_unreadable_photo_never_raises(tmp_path: Path, fake_pipeline: list) -> None:
    bad = tmp_path / "x_centre.jpg"
    bad.write_bytes(b"not an image")
    good = _write_sharp_jpeg(tmp_path / "a.jpg")
    result = measure_tread([bad, good], element_id="t", zones=[TreadZone.CENTRE, TreadZone.INNER])
    zones = _by_zone(result)
    assert zones[TreadZone.INNER].depth_mm == 2.0
    assert not zones[TreadZone.CENTRE].measured


def test_public_entry_point_forwards_zones(tmp_path: Path, fake_pipeline: list) -> None:
    """``rodi.tread.measure_tread`` is what the CLI/API registry calls: it must pass ``zones`` through (D-044)."""
    from rodi.tread import measure_tread as public_measure_tread

    paths = _photos(tmp_path, "a.jpg", "b.jpg")
    result = public_measure_tread(paths, element_id="t", zones=[TreadZone.OUTER, TreadZone.INNER])
    assert [h for _, h, _ in fake_pipeline] == [TreadZone.OUTER, TreadZone.INNER]
    assert _by_zone(result)[TreadZone.OUTER].depth_mm == 2.0


def test_registry_measurer_accepts_zones() -> None:
    """The real L3 behind ``get_services`` takes the contract's ``zones`` argument (no TypeError)."""
    from rodi.services import get_services

    result = get_services(use_mocks=False).measure_tread([], element_id="t", zones=[])
    assert result.status is Status.UNMEASURABLE
