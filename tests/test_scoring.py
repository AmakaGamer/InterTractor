"""results.csv rows and scoring of the correction script (D-018): honest about refusals and missing zones."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from rodi.contracts import (
    Origin,
    Status,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    WalkaroundResult,
    ZoneDepth,
)
from rodi.scoring import (
    Labels,
    ScoringError,
    csv_columns,
    format_table,
    norm_id,
    read_labels,
    result_row,
    score_l3,
    score_l5,
    score_l12,
    score_level,
    write_results_csv,
)
from rodi.tyre import parse_tyre_code


def code(element_id: str, text: str) -> TyreCodeResult:
    return parse_tyre_code(text, element_id=element_id)


def tread(
    element_id: str, depths: dict[TreadZone, float | None], origin: Origin = Origin.AUTO
) -> TreadResult:
    zones = [
        ZoneDepth(
            zone=zone,
            depth_mm=depth,
            uncertainty_mm=0.3 if depth is not None else None,
            confidence=0.8 if depth is not None else 0.0,
            status=Status.OK if depth is not None else Status.UNMEASURABLE,
        )
        for zone, depth in depths.items()
    ]
    complete = all(d is not None for d in depths.values()) and len(depths) == 3
    return TreadResult(
        element_id=element_id,
        status=Status.OK if complete else Status.LOW_CONFIDENCE,
        confidence=0.8,
        needs_verification=True,
        zones=zones,
        origin=origin,
        meta=code("x", "205/55 R16 91V").meta,
    )


ALL3 = {TreadZone.INNER: 4.0, TreadZone.CENTRE: 5.0, TreadZone.OUTER: 6.0}


def test_l1_row_has_flat_cells_and_empty_for_unknown() -> None:
    row = result_row(code("a", "205/55 R16 91V"))
    assert set(row) == set(csv_columns(1))
    assert (row["width_mm"], row["rim_in"], row["speed_symbol"], row["markings"], row["dot_year"]) == (
        "205",
        "16",
        "V",
        "",
        "",
    )


def test_l3_row_formats_one_decimal_and_blank_for_missing_zone() -> None:
    row = result_row(tread("t", {TreadZone.INNER: 4.04, TreadZone.CENTRE: None, TreadZone.OUTER: 6.0}))
    assert (row["inner_mm"], row["centre_mm"], row["outer_mm"], row["category"]) == ("4.0", "", "6.0", "")


def test_results_csv_sorted_and_deterministic(tmp_path: Path) -> None:
    results = [code("b", "205/55 R16 91V"), code("a", "garbage")]
    write_results_csv(tmp_path / "r.csv", 1, results)
    first = (tmp_path / "r.csv").read_bytes()
    write_results_csv(tmp_path / "r.csv", 1, list(reversed(results)))
    assert (tmp_path / "r.csv").read_bytes() == first
    with (tmp_path / "r.csv").open(newline="") as handle:
        assert [r["element_id"] for r in csv.DictReader(handle)] == ["a", "b"]


def test_origin_column_follows_status() -> None:
    assert list(csv_columns(1))[:3] == ["element_id", "status", "origin"]
    assert result_row(code("a", "205/55 R16 91V"))["origin"] == "auto"


def test_l12_scores_fields_and_counts_refusal_as_wrong() -> None:
    results = [code("a", "205/55 R16 91V"), code("b", "225/45 R17 94Y"), code("c", "garbage")]
    labels = [
        {"id": "a", "width_mm": "205", "rim_in": "16.0", "speed_symbol": "v"},
        {"id": "b", "width_mm": "235", "rim_in": "17", "speed_symbol": "Y"},
        {"id": "c", "width_mm": "195", "rim_in": "15", "speed_symbol": "H"},
        {"id": "zz", "width_mm": "195"},
    ]
    score = score_l12(results, Labels.from_rows(labels))
    assert score["fields"]["width_mm"] == {"n": 4, "accuracy": 0.25}
    assert score["fields"]["rim_in"] == {"n": 3, "accuracy": 0.6667}
    assert score["whole_code_accuracy"] == 0.25
    assert score["refused"] == ["c"]
    assert score["missing_predictions"] == ["zz"]
    assert score["mock"] is False


def test_l12_blank_label_cell_is_not_scored_and_markings_compare_as_sets() -> None:
    labels = [{"id": "a", "width_mm": "205", "rim_in": "", "markings": "XL|M+S"}]
    result = code("a", "205/55 R16 91V XL M+S")
    score = score_l12([result], Labels.from_rows(labels))
    assert "rim_in" not in score["fields"]
    assert score["fields"]["markings"]["accuracy"] == 1.0


def test_l3_mae_bias_and_missing_zone_is_excluded_but_reported() -> None:
    results = [
        tread("FL", ALL3),
        tread("FR", {TreadZone.INNER: 3.0, TreadZone.CENTRE: None, TreadZone.OUTER: 3.0}),
    ]
    labels = [
        {"tyre_id": "FL", "zone": "inner", "depth_mm": "4.5"},
        {"tyre_id": "FL", "zone": "inner", "depth_mm": "3.5"},  # averaged -> 4.0
        {"tyre_id": "FL", "zone": "centre", "depth_mm": "4.0"},
        {"tyre_id": "FL", "zone": "outer", "depth_mm": "6.0"},
        {"tyre_id": "FR", "zone": "inner", "depth_mm": "3.2"},
        {"tyre_id": "FR", "zone": "centre", "depth_mm": "3.0"},
        {"tyre_id": "FR", "zone": "outer", "depth_mm": "2.0"},
        {"tyre_id": "RL", "zone": "inner", "depth_mm": "5.0"},
    ]
    score = score_l3(results, Labels.from_rows(labels))
    assert score["n_labelled"] == 7 and score["n_missing"] == 2 and score["n_scored"] == 5
    assert score["coverage"] == round(5 / 7, 4)
    assert score["mae_mm"] == round((0 + 1 + 0 + 0.2 + 1.0) / 5, 3)
    assert score["bias_mm"] == round((0 + 1 + 0 - 0.2 + 1.0) / 5, 3)
    assert score["pct_within_0.5_mm"] == 0.6 and score["pct_within_1_mm"] == 1.0
    assert score["missing_predictions"] == ["RL"]
    assert score["refused"] == []


def test_l3_refused_tyre_is_listed_and_yields_no_mae() -> None:
    failed = TreadResult.failed(element_id="FL", status=Status.ERROR, reason="boom", method="cli")
    score = score_l3([failed], Labels.from_rows([{"tyre_id": "FL", "zone": "inner", "depth_mm": "4"}]))
    assert score["refused"] == ["FL"] and score["mae_mm"] is None and score["coverage"] == 0.0


def test_mock_origin_marks_score_as_mock() -> None:
    score = score_l3(
        [tread("FL", ALL3, Origin.MOCK)],
        Labels.from_rows([{"tyre_id": "FL", "zone": "inner", "depth_mm": "4"}]),
    )
    assert score["mock"] is True
    assert "MOCK" in format_table(3, score)


def test_score_level_without_labels_is_none_and_bad_l3_rows_are_skipped(tmp_path: Path) -> None:
    assert score_level(3, [], tmp_path) is None
    (tmp_path / "labels.csv").write_text(
        "tyre_id,zone,depth_mm\nFL,inner,abc\nFL,outer,5\n", encoding="utf-8"
    )
    score = score_level(3, [tread("FL", ALL3)], tmp_path)
    assert score is not None and score["n_labelled"] == 1


def test_read_labels_unreadable_file_raises_scoring_error(tmp_path: Path) -> None:
    with pytest.raises(ScoringError):
        read_labels(tmp_path / "missing.csv")


L5_TXT = """Vehículo: Test Car (Blanco)
Recorrido: x

#  | Zona | Desperfecto | Seguridad | Dónde se ve
1  | Paragolpes delantero, esquina izquierda | Rozaduras claras | Alta | 0:10-0:13
"""


def test_l5_scores_failed_car_as_all_missed(tmp_path: Path) -> None:
    (tmp_path / "car1.txt").write_text(L5_TXT, encoding="utf-8")
    failed = WalkaroundResult.failed(element_id="car1", status=Status.ERROR, reason="x", method="cli")
    score = score_l5([failed], tmp_path)
    assert score["available"] is True
    assert (score["tp"], score["fn"]) == (0, 1) and score["refused"] == ["car1"]
    assert score_level(5, [failed], tmp_path) is not None


# ----------------------------------------------------------------------------------- review fixes


def test_labels_semicolon_delimiter_decimal_comma_casefolded_header_and_cp1252(tmp_path: Path) -> None:
    path = tmp_path / "labels.csv"
    path.write_bytes("ID; Rim_In ;Width_MM\nFL_1;16,5;205\nFL_é;17;225\n".encode("cp1252"))
    labels = read_labels(path)
    assert labels.columns == {"id", "rim_in", "width_mm"} and labels.rows[0]["rim_in"] == "16,5"
    result = code("fl_1", "205/55 R16.5 91V")
    score = score_l12([result], labels)
    assert score["fields"]["rim_in"]["n"] == 2 and score["n_label_rows_skipped"] == 0
    assert score["missing_predictions"] == ["FL_é"]


def test_l3_semicolon_file_with_decimal_commas_scores(tmp_path: Path) -> None:
    (tmp_path / "labels.csv").write_text(
        "tyre_id;zone;depth_mm\nFL;inner;3,5\nFL;centre;5,0\n", encoding="utf-8"
    )
    score = score_level(3, [tread("FL", ALL3)], tmp_path)
    assert score is not None and score["n_scored"] == 2 and score["mae_mm"] == 0.25


def test_missing_required_column_is_a_visible_labels_error(tmp_path: Path) -> None:
    (tmp_path / "labels.csv").write_text("name,width_mm\na,205\n", encoding="utf-8")
    score = score_level(1, [code("a", "205/55 R16 91V")], tmp_path)
    assert score is not None and "id" in score["labels_error"] and score["n"] == 0
    assert "LABELS ERROR" in format_table(1, score)
    (tmp_path / "labels.csv").write_text("tyre_id,depth_mm\nFL,4\n", encoding="utf-8")
    bad3 = score_level(3, [tread("FL", ALL3)], tmp_path)
    assert bad3 is not None and "zone" in bad3["labels_error"]


def test_id_normalisation_matches_extensions_case_and_paths() -> None:
    assert norm_id("Sidewall A.JPG") == norm_id("sidewall_a") == "sidewall_a"
    assert norm_id("l2/IMG_1.png") == "img_1"
    assert norm_id("car.v2") == "car.v2"  # not a media extension


def test_id_mismatch_adds_hint_and_matching_ignores_extension() -> None:
    results = [code("sidewall_a", "205/55 R16 91V")]
    ok = score_l12(results, Labels.from_rows([{"id": "SIDEWALL_A.jpg", "width_mm": "205"}]))
    assert ok["missing_predictions"] == [] and ok["id_hint"] is None
    bad = score_l12(results, Labels.from_rows([{"id": "IMG_0001", "width_mm": "205"}]))
    assert bad["id_hint"] is not None and "IMG_0001 vs sidewall_a" in bad["id_hint"]
    assert "WARNING" in format_table(2, bad)


def test_markings_blank_means_none_expected_but_dot_blank_is_only_counted() -> None:
    result = code("a", "205/55 R16 91V XL")
    row = {"id": "a", "width_mm": "205", "markings": "", "dot_week": "", "dot_year": ""}
    score = score_l12([result], Labels.from_rows([row]))
    assert score["fields"]["markings"]["accuracy"] == 0.0
    assert "dot_week" not in score["fields"] and score["n_unlabelled_predictions"] == 0
    plain = score_l12([code("a", "205/55 R16 91V")], Labels.from_rows([row]))
    assert plain["fields"]["markings"]["accuracy"] == 1.0
    # without a markings column nothing about markings is scored
    assert "markings" not in score_l12([result], Labels.from_rows([{"id": "a", "width_mm": "205"}]))["fields"]


def test_unlabelled_dot_prediction_is_counted() -> None:
    result = code("a", "205/55 R16 91V DOT 2319")
    row = {"id": "a", "width_mm": "205", "dot_week": "", "dot_year": ""}
    score = score_l12([result], Labels.from_rows([row]))
    assert score["n_unlabelled_predictions"] == 2 and "dot_week" not in score["fields"]


@pytest.mark.parametrize("bad", ["nan", "inf", "-1", "31", "abc", ""])
def test_l3_non_finite_or_out_of_range_gauge_is_skipped_and_counted(bad: str) -> None:
    labels = Labels.from_rows(
        [
            {"tyre_id": "FL", "zone": "inner", "depth_mm": bad},
            {"tyre_id": "FL", "zone": "outer", "depth_mm": "6"},
        ]
    )
    score = score_l3([tread("FL", ALL3)], labels)
    assert score["n_labelled"] == 1 and score["n_label_rows_skipped"] == 1 and score["mae_mm"] == 0.0


def test_l3_zone_aliases_and_unknown_zones() -> None:
    rows = [
        {"tyre_id": "FL", "zone": "Center", "depth_mm": "5"},
        {"tyre_id": "FL", "zone": "INT", "depth_mm": "4"},
        {"tyre_id": "FL", "zone": "exterior", "depth_mm": "6"},
        {"tyre_id": "FL", "zone": "left", "depth_mm": "6"},
    ]
    score = score_l3([tread("FL", ALL3)], Labels.from_rows(rows))
    assert score["n_labelled"] == 3 and score["mae_mm"] == 0.0
    assert score["unknown_zones"] == ["left"] and score["n_label_rows_skipped"] == 1


def test_l3_prediction_is_rounded_to_a_tenth_before_comparing() -> None:
    result = tread("FL", ALL3)
    zone = result.zones[0].model_copy(update={"depth_mm": 4.04})  # bypasses the contract rounding on purpose
    unrounded = result.model_copy(update={"zones": [zone, *result.zones[1:]]})
    score = score_l3([unrounded], Labels.from_rows([{"tyre_id": "FL", "zone": "inner", "depth_mm": "4.0"}]))
    assert score["mae_mm"] == 0.0


def test_l5_malformed_txt_skips_only_that_car_and_txt_without_video_is_all_missed(tmp_path: Path) -> None:
    (tmp_path / "bad.txt").write_text("not a ficha", encoding="utf-8")
    (tmp_path / "novideo.txt").write_text(L5_TXT, encoding="utf-8")
    (tmp_path / "car1.txt").write_text(L5_TXT, encoding="utf-8")
    failed = WalkaroundResult.failed(element_id="car1", status=Status.ERROR, reason="x", method="cli")
    bad_video = WalkaroundResult.failed(element_id="bad", status=Status.ERROR, reason="x", method="cli")
    score = score_l5([failed, bad_video], tmp_path)
    assert score["available"] is True
    assert score["labels_errors"] == ["bad"] and score["missing_predictions"] == ["novideo"]
    assert score["cars"] == ["car1", "novideo"] and score["fn"] == 2 and score["refused"] == ["car1"]
