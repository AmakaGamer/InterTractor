from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from rodi.contracts import FlagCode
from rodi.damage.frames import (
    MIN_USABLE_FRAMES,
    SelectedFrame,
    decode_jpeg,
    hamming_distance,
    probe_video,
    select_frames,
)
from rodi.errors import InputQualityError

VideoFactory = Callable[..., Path]


def test_moving_video_about_one_frame_per_second(make_video: VideoFactory) -> None:
    sel = select_frames(make_video(12.0))
    assert 10 <= len(sel.frames) <= 12
    assert all(isinstance(f.jpeg, bytes) and f.jpeg for f in sel.frames)
    ts = [f.t_s for f in sel.frames]
    assert ts == sorted(ts)
    assert sel.probe.duration_s == pytest.approx(12.0)
    assert not sel.quality.flags


def test_blurred_segment_dropped(make_video: VideoFactory) -> None:
    sel = select_frames(make_video(16.0, blur=(4.0, 8.0)))
    assert all(not (4.0 <= f.t_s < 8.0) for f in sel.frames)
    assert sel.quality.dropped_blurry >= 3
    assert all(f.rel_sharpness >= 0.35 for f in sel.frames)
    assert FlagCode.BLURRY in {f.code for f in sel.quality.flags}


def test_static_segment_deduped(make_video: VideoFactory) -> None:
    sel = select_frames(make_video(16.0, static=(4.0, 10.0)))
    in_static = [f for f in sel.frames if 4.0 <= f.t_s < 10.0]
    assert len(in_static) <= 1
    assert sel.quality.dropped_duplicate >= 4
    for a, b in zip(sel.frames, sel.frames[1:], strict=False):
        assert hamming_distance(a.dhash, b.dhash) > 6


def test_max_frames_raises_interval(make_video: VideoFactory) -> None:
    sel = select_frames(make_video(20.0), max_frames=10)
    assert sel.interval_s == pytest.approx(2.0)
    assert len(sel.frames) <= 10


def test_result_holds_bytes_not_arrays(make_video: VideoFactory) -> None:
    sel = select_frames(make_video(12.0))
    for f in sel.frames:
        assert isinstance(f.jpeg, bytes)
        assert all(isinstance(v, int | float | bytes) for v in (f.index, f.t_s, f.sharpness, f.dhash, f.jpeg))
    img = decode_jpeg(sel.frames[0])
    assert img.shape == (sel.frames[0].height_px, sel.frames[0].width_px, 3)


def test_deterministic(make_video: VideoFactory) -> None:
    path = make_video(12.0)
    assert select_frames(path) == select_frames(path)


def test_uniform_video_has_too_few_frames(make_video: VideoFactory) -> None:
    path = make_video(12.0, brightness=5)
    with pytest.raises(InputQualityError):
        select_frames(path)


def test_corrupt_bytes(tmp_path: Path) -> None:
    p = tmp_path / "bad.mp4"
    p.write_bytes(b"not a video at all" * 100)
    with pytest.raises(InputQualityError):
        probe_video(p)


def test_empty_file_and_missing(tmp_path: Path) -> None:
    p = tmp_path / "empty.mp4"
    p.write_bytes(b"")
    with pytest.raises(InputQualityError, match="empty"):
        probe_video(p)
    with pytest.raises(InputQualityError):
        probe_video(tmp_path / "missing.mp4")


def test_too_short(make_video: VideoFactory) -> None:
    with pytest.raises(InputQualityError, match="short"):
        probe_video(make_video(2.0))


def test_tiny_resolution(make_video: VideoFactory) -> None:
    with pytest.raises(InputQualityError, match="resolution"):
        probe_video(make_video(8.0, size=(100, 100)))


def test_size_cap(make_video: VideoFactory) -> None:
    with pytest.raises(InputQualityError, match="limit"):
        probe_video(make_video(6.0), max_upload_mb=0)


def test_min_usable_frames_constant() -> None:
    assert MIN_USABLE_FRAMES == 8
    assert SelectedFrame.__dataclass_params__.frozen  # type: ignore[attr-defined]
