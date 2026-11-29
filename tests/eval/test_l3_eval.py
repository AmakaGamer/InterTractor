"""Smoke tests for the L3 eval harness — exercise the metric logic with a fake measurer."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from eval.l3_eval import (
    FULL_POINTS_MAE_MM,
    DepthBucket,
    EvalReport,
    LabelRow,
    bucket_for,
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
        n_by_bucket=dict.fromkeys(DepthBucket, 0),
        mae_by_bucket_mm=dict.fromkeys(DepthBucket),
        pct_correct_bucket=None,
    )
    md = format_report_md(report)
    assert "method `stub`" in md
    assert "Unmeasurable: 3" in md
    assert "traffic-light bucket" in md


def test_report_as_json_is_serialisable() -> None:
    rows = [_label("t1", TreadZone.INNER, 5.5)]
    report = evaluate(rows, Path(), _biased_measurer(0.0), method="fake")
    payload = report_as_json(report)
    assert payload["method"] == "fake"
    assert payload["full_threshold_mm"] == FULL_POINTS_MAE_MM
    assert payload["mae_by_zone_mm"]["inner"] == pytest.approx(0.0)
    assert payload["pct_correct_bucket"] == pytest.approx(100.0)
    assert payload["n_by_bucket"]["correct"] == 1


@pytest.mark.parametrize(
    ("depth_mm", "expected"),
    [
        (0.0, DepthBucket.ILLEGAL),
        (1.5, DepthBucket.ILLEGAL),
        (1.6, DepthBucket.CHANGE),  # boundary: 1.6 lands in CHANGE (safe side)
        (2.9, DepthBucket.CHANGE),
        (3.0, DepthBucket.PLAN),
        (3.9, DepthBucket.PLAN),
        (4.0, DepthBucket.CORRECT),
        (8.0, DepthBucket.CORRECT),
    ],
)
def test_bucket_for_classifies_traffic_light_bands(depth_mm: float, expected: DepthBucket) -> None:
    assert bucket_for(depth_mm) is expected


def test_evaluate_splits_mae_by_ground_truth_bucket() -> None:
    # Four labelled zones — one per bucket — with a biased measurer so the
    # per-bucket MAE is visible (and not identical to the overall).
    rows = [
        _label("t1", TreadZone.INNER, 1.0),  # ILLEGAL
        _label("t1", TreadZone.CENTRE, 2.0),  # CHANGE
        _label("t1", TreadZone.OUTER, 3.5),  # PLAN
        _label("t2", TreadZone.CENTRE, 5.0),  # CORRECT
    ]

    def _measurer(
        images: Sequence[Path],
        *,
        element_id: str,
        position: TyrePosition | None = None,
    ) -> TreadResult:
        del images, position
        # Each tyre gets its three zones at gt + 0.2 mm (same bucket as gt).
        gts = {
            "t1": {TreadZone.INNER: 1.0, TreadZone.CENTRE: 2.0, TreadZone.OUTER: 3.5},
            "t2": {TreadZone.INNER: 5.0, TreadZone.CENTRE: 5.0, TreadZone.OUTER: 5.0},
        }[element_id]
        return _perfect_result(element_id, {z: d + 0.2 for z, d in gts.items()})

    report = evaluate(rows, Path(), _measurer, method="fake")
    assert report.n_by_bucket[DepthBucket.ILLEGAL] == 1
    assert report.n_by_bucket[DepthBucket.CHANGE] == 1
    assert report.n_by_bucket[DepthBucket.PLAN] == 1
    assert report.n_by_bucket[DepthBucket.CORRECT] == 1
    assert report.mae_by_bucket_mm[DepthBucket.ILLEGAL] == pytest.approx(0.2)
    assert report.mae_by_bucket_mm[DepthBucket.CORRECT] == pytest.approx(0.2)
    # Predicted stays in same bucket as gt for every row.
    assert report.pct_correct_bucket == pytest.approx(100.0)


def test_evaluate_flags_cross_bucket_prediction() -> None:
    # Ground truth sits in ILLEGAL; predicted lands in CHANGE — abs error is
    # tiny (0.3 mm) but the traffic-light verdict flips, so the bucket match
    # rate must drop even though per-bucket MAE stays small.
    rows = [_label("t1", TreadZone.INNER, 1.5)]  # ILLEGAL (<1.6)

    def _just_over(
        images: Sequence[Path],
        *,
        element_id: str,
        position: TyrePosition | None = None,
    ) -> TreadResult:
        del images, position
        # Inner is the row under test; centre/outer are required by the
        # TreadResult invariant but unused by this eval row.
        return _perfect_result(
            element_id,
            {TreadZone.INNER: 1.8, TreadZone.CENTRE: 5.0, TreadZone.OUTER: 5.0},
        )

    report = evaluate(rows, Path(), _just_over, method="fake")
    assert report.mae_overall_mm == pytest.approx(0.3)
    assert report.n_by_bucket[DepthBucket.ILLEGAL] == 1
    assert report.pct_correct_bucket == pytest.approx(0.0)


def test_evaluate_bucket_mae_none_when_no_zones_in_bucket() -> None:
    # Every labelled zone is in CORRECT; the other buckets must have n=0 and
    # MAE=None (distinct from "measured and accurate").
    rows = [
        _label("t1", TreadZone.INNER, 5.5),
        _label("t1", TreadZone.CENTRE, 6.0),
        _label("t1", TreadZone.OUTER, 5.7),
    ]
    report = evaluate(rows, Path(), _biased_measurer(0.0), method="fake")
    assert report.n_by_bucket[DepthBucket.ILLEGAL] == 0
    assert report.n_by_bucket[DepthBucket.CHANGE] == 0
    assert report.n_by_bucket[DepthBucket.PLAN] == 0
    assert report.n_by_bucket[DepthBucket.CORRECT] == 3
    assert report.mae_by_bucket_mm[DepthBucket.ILLEGAL] is None
    assert report.mae_by_bucket_mm[DepthBucket.CORRECT] == pytest.approx(0.0)
