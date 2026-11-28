"""Smoke tests for the L3 eval harness — exercise the metric logic with a fake measurer."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from eval.l3_eval import (
    FULL_POINTS_MAE_MM,
    EvalReport,
    LabelRow,
    evaluate,
    format_report_md,
    load_labels,
    report_as_json,
)
from rodi.contracts import (
    Meta,
    Status,
    TreadResult,
    TreadZone,
    TyrePosition,
    ZoneDepth,
)


def _label(tyre_id: str, zone: TreadZone, depth_mm: float, photos: tuple[str, ...] = ()) -> LabelRow:
    return LabelRow(
        tyre_id=tyre_id,
        position=TyrePosition.FL,
        zone=zone,
        depth_mm=depth_mm,
        photo_files=photos,
        lighting="daylight",
        phone="iphone_13",
        reference="coin_eur2",
        notes="",
    )


def _perfect_result(element_id: str, depths: dict[TreadZone, float]) -> TreadResult:
    return TreadResult(
        status=Status.OK,
        confidence=0.9,
        needs_verification=False,
        meta=Meta(method="fake"),
        element_id=element_id,
        position=TyrePosition.FL,
        zones=[
            ZoneDepth(
                zone=z,
                depth_mm=d,
                uncertainty_mm=0.1,
                confidence=0.9,
                status=Status.OK,
            )
            for z, d in depths.items()
        ],
    )


def _biased_measurer(offset_mm: float):
    def _call(
        images: Sequence[Path],
        *,
        element_id: str,
        position: TyrePosition | None = None,
    ) -> TreadResult:
        del images, position
        return _perfect_result(
            element_id,
            {
                TreadZone.INNER: 5.5 + offset_mm,
                TreadZone.CENTRE: 6.0 + offset_mm,
                TreadZone.OUTER: 5.7 + offset_mm,
            },
        )

    return _call


def _unmeasurable_measurer(
    images: Sequence[Path],
    *,
    element_id: str,
    position: TyrePosition | None = None,
) -> TreadResult:
    del images, position
    return TreadResult.failed(
        element_id=element_id,
        status=Status.UNMEASURABLE,
        reason="fake stub",
        method="fake",
    )


def test_evaluate_computes_zero_error_when_measurer_is_perfect() -> None:
    rows = [
        _label("t1", TreadZone.INNER, 5.5),
        _label("t1", TreadZone.CENTRE, 6.0),
        _label("t1", TreadZone.OUTER, 5.7),
    ]
    measurer = _biased_measurer(offset_mm=0.0)
    report = evaluate(rows, Path(), measurer, method="fake")
    assert report.n_tyres == 1
    assert report.n_zones == 3
    assert report.n_unmeasurable == 0
    assert report.mae_overall_mm == pytest.approx(0.0)
    assert report.bias_mm == pytest.approx(0.0)
    assert report.pct_within_full == pytest.approx(100.0)


def test_evaluate_mae_tracks_bias() -> None:
    rows = [
        _label("t1", TreadZone.INNER, 5.5),
        _label("t1", TreadZone.CENTRE, 6.0),
        _label("t1", TreadZone.OUTER, 5.7),
    ]
    measurer = _biased_measurer(offset_mm=0.7)
    report = evaluate(rows, Path(), measurer, method="fake")
    assert report.mae_overall_mm == pytest.approx(0.7, abs=0.05)
    assert report.bias_mm == pytest.approx(0.7, abs=0.05)
    assert report.pct_within_full == pytest.approx(0.0)
    assert report.pct_within_partial == pytest.approx(100.0)


def test_evaluate_handles_unmeasurable_measurer() -> None:
    rows = [_label("t1", TreadZone.INNER, 3.0)]
    report = evaluate(rows, Path(), _unmeasurable_measurer, method="stub")
    assert report.n_unmeasurable == 1
    assert report.mae_overall_mm is None
    assert report.pct_within_full is None
    assert report.worst_cases == ()


def test_load_labels_skips_rows_without_depth(tmp_path: Path) -> None:
    csv_path = tmp_path / "labels.csv"
    csv_path.write_text(
        "tyre_id,position,zone,depth_mm,photo_files,lighting,phone,reference,notes\n"
        "t1,FL,inner,3.2,a.jpg;b.jpg,daylight,iphone_13,coin_eur2,ok\n"
        "t2,FR,centre,,only_photos.jpg,daylight,iphone_13,coin_eur2,pending\n",
        encoding="utf-8",
    )
    rows = load_labels(csv_path)
    assert len(rows) == 1
    assert rows[0].tyre_id == "t1"
    assert rows[0].photo_files == ("a.jpg", "b.jpg")
    assert rows[0].depth_mm == pytest.approx(3.2)


def test_format_report_md_renders_without_measured_rows() -> None:
    report = EvalReport(
        method="stub",
        n_tyres=1,
        n_zones=3,
        n_unmeasurable=3,
        mae_overall_mm=None,
        mae_by_zone_mm=dict.fromkeys(TreadZone),
        bias_mm=None,
        pct_within_full=None,
        pct_within_partial=None,
        worst_cases=(),
    )
    md = format_report_md(report)
    assert "method `stub`" in md
    assert "Unmeasurable: 3" in md


def test_report_as_json_is_serialisable() -> None:
    rows = [_label("t1", TreadZone.INNER, 5.5)]
    report = evaluate(rows, Path(), _biased_measurer(0.0), method="fake")
    payload = report_as_json(report)
    assert payload["method"] == "fake"
    assert payload["full_threshold_mm"] == FULL_POINTS_MAE_MM
    assert payload["mae_by_zone_mm"]["inner"] == pytest.approx(0.0)
