"""Image gate, quality report and view generation (plan step 2). Synthetic images only."""

from __future__ import annotations

import importlib.util
import io
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from rodi.contracts import FlagCode
from rodi.errors import InputQualityError
from rodi.tyre import imageprep
from rodi.tyre.imageprep import ViewSet, build_views, prepare_bytes, prepare_image, tile_boxes

# Tests run with --import-mode=importlib, so the shared factory is loaded by path.
_spec = importlib.util.spec_from_file_location(
    "tests_fixtures_degrade", Path(__file__).parents[1] / "fixtures" / "degrade.py"
)
assert _spec is not None and _spec.loader is not None
dg = importlib.util.module_from_spec(_spec)
sys.modules["tests_fixtures_degrade"] = dg
_spec.loader.exec_module(dg)


def _codes(prepared: imageprep.PreparedImage) -> set[FlagCode]:
    return {f.code for f in prepared.quality.flags}


def _prep(img: Image.Image, **kw: object):  # type: ignore[no-untyped-def]
    return prepare_bytes(dg.to_bytes(img), name="x.jpg", **kw)


def test_cv2_not_imported_by_package() -> None:
    code = "import sys, rodi.tyre; assert 'cv2' not in sys.modules and 'pillow_heif' not in sys.modules"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603 - fixed argv, no untrusted input


def test_clean_image_has_no_flags() -> None:
    p = _prep(dg.make_sidewall())
    assert p.quality.flags == ()
    assert p.quality.unusable_reason is None
    assert p.quality.sharpness > imageprep.BLUR_BELOW


def test_blur_flagged() -> None:
    assert FlagCode.BLURRY in _codes(_prep(dg.blur(dg.make_sidewall())))


def test_dark_overexposed_glare_flagged() -> None:
    base = dg.make_sidewall()
    assert FlagCode.UNDEREXPOSED in _codes(_prep(dg.darken(base, 0.4)))
    assert FlagCode.OVEREXPOSED in _codes(_prep(dg.overexpose(base, 3.0)))
    glare = _prep(dg.add_glare(base))
    assert FlagCode.GLARE in _codes(glare)
    assert glare.quality.glare_fraction > imageprep.GLARE_BLOB_FRACTION_ABOVE


def test_noise_and_rotated_and_cropped_do_not_crash() -> None:
    base = dg.make_sidewall()
    for img in (dg.add_noise(base), dg.rotate(base), dg.crop(base)):
        assert _prep(img).quality.width_px > 0


def test_near_black_unusable() -> None:
    p = _prep(dg.darken(dg.make_sidewall(), 0.02))
    assert p.quality.unusable_reason is not None


def test_tiny_unusable_and_low_res_flagged() -> None:
    tiny = _prep(dg.tiny(dg.make_sidewall(), 64))
    assert tiny.quality.unusable_reason is not None
    assert FlagCode.LOW_RESOLUTION in _codes(tiny)
    low = _prep(dg.tiny(dg.make_sidewall(), 500))
    assert low.quality.unusable_reason is None
    assert FlagCode.LOW_RESOLUTION in _codes(low)


@pytest.mark.parametrize(
    "data",
    [b"", dg.wrong_format(), dg.corrupted(dg.to_bytes(dg.make_sidewall()))],
    ids=["empty", "text", "truncated"],
)
def test_bad_bytes_raise_input_quality_error(data: bytes) -> None:
    with pytest.raises(InputQualityError):
        prepare_bytes(data, name="bad.jpg")


def test_unsupported_format_rejected() -> None:
    with pytest.raises(InputQualityError, match="unsupported"):
        prepare_bytes(dg.to_bytes(dg.make_sidewall((300, 300)), "BMP"), name="a.bmp")


def test_path_gate_names_only_basename(tmp_path: Path) -> None:
    bad = tmp_path / "secret_dir_name" / "x.jpg"
    bad.parent.mkdir()
    bad.write_bytes(dg.wrong_format())
    with pytest.raises(InputQualityError) as ei:
        prepare_image(bad)
    assert "secret_dir_name" not in str(ei.value)
    with pytest.raises(InputQualityError):
        prepare_image(tmp_path / "missing.jpg")


def test_size_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(imageprep, "MAX_FILE_BYTES", 100)
    with pytest.raises(InputQualityError, match="larger"):
        prepare_bytes(dg.to_bytes(dg.make_sidewall()), name="big.jpg")


def test_decompression_bomb_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(imageprep, "MAX_DECODE_PIXELS", 1000)
    with pytest.raises(InputQualityError, match="too large"):
        _prep(dg.make_sidewall((400, 300)))


def test_exif_orientation_swaps_dimensions() -> None:
    img = dg.make_sidewall((1000, 600))
    p = prepare_bytes(dg.exif_rotated(img, 6), name="r.jpg")
    assert p.pixels.size == (600, 1000)
    assert (p.quality.width_px, p.quality.height_px) == (600, 1000)


def test_huge_downscaled_not_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(imageprep, "MAX_LONG_EDGE_PX", 2000)
    p = _prep(dg.huge((4000, 3000)))
    assert max(p.pixels.size) == 2000


def test_tiles_count_and_order() -> None:
    big = _prep(dg.huge((4000, 3000)))
    views = build_views(big)
    assert len(views) == 5
    sizes = [Image.open(io.BytesIO(v.data)).size for v in views]
    assert max(sizes[0]) == 1600
    assert all(max(s) <= 1600 for s in sizes)
    boxes = tile_boxes(4000, 3000)
    assert [(b[0], b[1]) for b in boxes] == [(0, 0), (1800, 0), (0, 1350), (1800, 1350)]
    assert boxes[0][2] - boxes[1][0] == 400  # 10% overlap
    small = _prep(dg.make_sidewall((1200, 900)))
    assert len(build_views(small)) == 1


def test_views_have_no_exif_and_are_jpeg() -> None:
    p = prepare_bytes(dg.exif_rotated(dg.make_sidewall((2000, 1500)), 6), name="r.jpg")
    for v in build_views(p):
        assert v.mime_type == "image/jpeg"
        im = Image.open(io.BytesIO(v.data))
        assert im.format == "JPEG"
        assert len(im.getexif()) == 0


def test_deterministic_hash_and_views() -> None:
    data = dg.to_bytes(dg.huge((3000, 2000)))
    a, b = prepare_bytes(data, name="a.jpg"), prepare_bytes(data, name="b.jpg")
    assert a.sha256 == b.sha256
    assert [v.data for v in build_views(a)] == [v.data for v in build_views(b)]


def test_enhanced_differs_from_plain() -> None:
    p = _prep(dg.huge((2000, 1500)))
    plain, enhanced = build_views(p), build_views(p, ViewSet.ENHANCED)
    assert len(plain) == len(enhanced) == 5
    assert plain[0].data != enhanced[0].data


def test_png_and_rgba_accepted() -> None:
    rgba = dg.make_sidewall((600, 400)).convert("RGBA")
    p = prepare_bytes(dg.to_bytes(rgba, "PNG"), name="a.png")
    assert p.pixels.mode == "RGB"


def test_heic_roundtrip_or_skip() -> None:
    pytest.importorskip("pillow_heif")
    import pillow_heif

    pillow_heif.register_heif_opener()
    buf = io.BytesIO()
    try:
        dg.make_sidewall((600, 400)).save(buf, format="HEIF")
    except Exception:  # encoder may be missing on this platform
        pytest.skip("HEIF encoder not available")
    assert prepare_bytes(buf.getvalue(), name="a.heic").pixels.size == (600, 400)


def test_heic_without_plugin_is_input_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(imageprep, "_heif_registered", False)
    monkeypatch.setitem(sys.modules, "pillow_heif", None)  # makes ``import pillow_heif`` raise ImportError
    data = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 32
    with pytest.raises(InputQualityError, match="HEIC not supported"):
        prepare_bytes(data, name="a.heic")


def test_decode_pixel_cap_is_100m_and_decode_does_not_use_global_warning_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import warnings

    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("warnings.catch_warnings is not thread-safe")

    assert imageprep.MAX_DECODE_PIXELS == 100_000_000
    monkeypatch.setattr(warnings, "catch_warnings", boom)
    _prep(dg.make_sidewall((400, 300)))  # decodes without touching the warnings machinery


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_oversized_header_is_rejected_before_decoding(monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    Image.new("1", (10_100, 10_000)).save(buf, format="PNG")  # 101 MP, a few KB on disk
    monkeypatch.setattr(Image.Image, "load", lambda *_a, **_k: pytest.fail("pixels were decoded"))
    with pytest.raises(InputQualityError, match="too large"):
        prepare_bytes(buf.getvalue(), name="bomb.png")


def test_the_view_sets_of_one_read_chain_have_pairwise_different_bytes() -> None:
    """Every strategy's reads (first view set, CLAHE re-read, sharpened tie-break) send different bytes.

    OVERVIEW and OVERVIEW_TILES may coincide below the tile threshold: they are alternative first reads,
    never sent in the same chain.
    """
    from rodi.tyre.sidewall import STRATEGIES

    for size in ((1200, 900), (2400, 1800)):  # below and above the tile threshold
        p = _prep(dg.make_sidewall(size))
        for strategy in STRATEGIES.values():
            chain = (strategy.first, ViewSet.ENHANCED, ViewSet.SHARPENED)
            sets = [tuple(v.data for v in build_views(p, vs)) for vs in chain]
            assert len(set(sets)) == 3
            assert sets == [tuple(v.data for v in build_views(p, vs)) for vs in chain]  # deterministic


def test_overview_alone_drops_the_tiles_of_a_large_photo() -> None:
    p = _prep(dg.make_sidewall((2400, 1800)))
    assert len(build_views(p, ViewSet.OVERVIEW)) == 1 and len(build_views(p, ViewSet.OVERVIEW_TILES)) == 5
