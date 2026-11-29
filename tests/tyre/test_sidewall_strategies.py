"""L2 read strategies (plan A-l2-sidewall step 6): call counts, view sets, settings sync, eval wiring. Offline."""

from __future__ import annotations

import importlib.util
import sys
import typing
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest
from pydantic import BaseModel

from rodi.config import Settings
from rodi.contracts import Status, TyreCodeResult
from rodi.llm import FakeLLMClient
from rodi.tyre import sidewall
from rodi.tyre.sidewall import STRATEGIES, read_sidewall
from rodi.tyre.vlm_schema import ImageProblem, Legibility, SidewallRead, TextRegion

_FIX = Path(__file__).parents[1] / "fixtures" / "degrade.py"
_spec = importlib.util.spec_from_file_location("tests_fixtures_degrade", _FIX)
assert _spec is not None and _spec.loader is not None
dg = sys.modules.get("tests_fixtures_degrade") or importlib.util.module_from_spec(_spec)
if "tests_fixtures_degrade" not in sys.modules:
    sys.modules["tests_fixtures_degrade"] = dg
    _spec.loader.exec_module(dg)

REF = date(2026, 6, 1)


def _region(text: str | None, conf: float = 0.95, leg: Legibility = Legibility.CLEAR) -> TextRegion | None:
    return None if text is None else TextRegion(text=text, legibility=leg, confidence=conf)


def _read(
    size: str | None = "205/55 R16 91V", dot: str | None = "DOT 4B2X 3423", **kw: object
) -> SidewallRead:
    return SidewallRead(
        sidewall_visible=bool(kw.get("visible", True)),
        image_problems=list(kw.get("problems", [])),  # type: ignore[call-overload]
        size_line=_region(size),
        dot_line=_region(dot),
        markings=[],
        text_rotation_deg=kw.get("turn", 0),  # type: ignore[arg-type]
    )


def _photo(tmp_path: Path, size_px: tuple[int, int] = (1200, 900)) -> Path:
    path = tmp_path / "a.jpg"
    path.write_bytes(dg.to_bytes(dg.make_sidewall(size_px=size_px)))
    return path


def _run(
    tmp_path: Path,
    strategy: str,
    responses: list[BaseModel | str | Exception],
    size_px: tuple[int, int] = (1200, 900),
) -> tuple[TyreCodeResult, FakeLLMClient]:
    client = FakeLLMClient(responses=responses)
    result = read_sidewall(
        [_photo(tmp_path, size_px)], element_id="t1", client=client, reference_date=REF, strategy=strategy
    )
    return result, client


def test_settings_literal_lists_exactly_the_strategies() -> None:
    hint = typing.get_type_hints(Settings)["l2_read_strategy"]
    assert set(typing.get_args(hint)) == set(STRATEGIES)
    assert Settings().l2_read_strategy == "overview_tiles_upright"  # D-028


def test_baseline_corroborates_a_clean_read_and_can_be_ok(tmp_path: Path) -> None:
    result, client = _run(tmp_path, "baseline", [_read()] * 3)
    assert len(client.calls) == 2 and result.status is Status.OK
    assert result.meta.extra["read_strategy"] == "baseline"


@pytest.mark.parametrize("name", ["overview", "overview_tiles"])
def test_single_read_strategies_make_one_call_and_can_be_ok_when_confident(tmp_path: Path, name: str) -> None:
    result, client = _run(tmp_path, name, [_read()] * 3)
    assert len(client.calls) == 1
    assert result.status is Status.OK  # D-030: a clear confident read is ok without a second call
    assert result.spec is not None and result.spec.width_mm == 205


def test_overview_sends_one_image_where_tiles_send_five(tmp_path: Path) -> None:
    big = (2400, 1600)  # >= 1600 px long edge: tiles are added
    _, tiles = _run(tmp_path, "overview_tiles", [_read()], size_px=big)
    _, overview = _run(tmp_path, "overview", [_read()], size_px=big)
    assert tiles.calls[0][1] == 5 and overview.calls[0][1] == 1


def test_no_tiebreak_stops_after_two_conflicting_reads(tmp_path: Path) -> None:
    doubt = TextRegion(text="205/55 R16 9?V", legibility=Legibility.PARTIAL, confidence=0.5)
    conflicting: list[BaseModel | str | Exception] = [
        SidewallRead(
            sidewall_visible=True,
            image_problems=[],
            size_line=doubt,
            dot_line=_region("DOT 4B2X 3423"),
            markings=[],
            text_rotation_deg=0,
        ),
        _read(size="205/55 R16 97V"),
        _read(size="205/55 R16 97V"),
    ]
    _, base = _run(tmp_path, "baseline", list(conflicting))
    _, no_tb = _run(tmp_path, "no_tiebreak", list(conflicting))
    assert len(base.calls) == 3 and len(no_tb.calls) == 2


def test_verify_always_rereads_even_a_confident_non_tyre(tmp_path: Path) -> None:
    not_tyre = _read(size=None, dot=None, visible=False, problems=[ImageProblem.NOT_A_TYRE])
    _, base = _run(tmp_path, "baseline", [not_tyre] * 2)
    result, always = _run(tmp_path, "verify_always", [not_tyre] * 2)
    assert len(base.calls) == 1 and len(always.calls) == 2
    assert result.status is Status.UNMEASURABLE


def test_unknown_strategy_is_an_error_without_calls(tmp_path: Path) -> None:
    result, client = _run(tmp_path, "magic", [_read()])
    assert result.status is Status.ERROR and "unknown read strategy" in (result.reason or "")
    assert client.calls == []


def test_settings_strategy_is_used_when_none_is_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sidewall, "get_settings", lambda: Settings(l2_read_strategy="overview"))
    client = FakeLLMClient(responses=[_read()] * 3)
    result = read_sidewall([_photo(tmp_path)], element_id="t1", client=client, reference_date=REF)
    assert len(client.calls) == 1 and result.meta.extra["read_strategy"] == "overview"


# --------------------------------------------------------------------------------- eval --variant wiring


def _load_eval() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "eval" / "l1l2_eval.py"
    spec = importlib.util.spec_from_file_location("l1l2_eval_strategy_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_eval_variant_selects_the_reader_strategy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ev = _load_eval()
    (tmp_path / "t01").mkdir()
    (tmp_path / "t01" / "size.jpg").write_bytes(b"x")
    header = (
        "file,tyre_id,split,width_mm,aspect_ratio,rim_in,load_index,speed_symbol,markings,dot_week,dot_year"
    )
    (tmp_path / "labels.csv").write_text(
        f"{header}\nt01/size.jpg,t01,dev,205,55,16,91,V,,,\n", encoding="utf-8"
    )
    seen: list[str | None] = []

    def fake_read(
        images: list[Path], *, element_id: str, strategy: str | None = None, **_: object
    ) -> TyreCodeResult:
        seen.append(strategy)
        return TyreCodeResult.failed(
            level=2, element_id=element_id, status=Status.UNMEASURABLE, reason="fake", method="fake"
        )

    monkeypatch.setattr(sidewall, "read_sidewall", fake_read)
    assert ev.main(["--labels", str(tmp_path / "labels.csv"), "--variant", "overview"]) == 0
    assert seen == ["overview"]


def test_eval_rejects_an_unknown_variant(tmp_path: Path) -> None:
    ev = _load_eval()
    with pytest.raises(SystemExit) as exc:
        ev.main(["--labels", str(tmp_path / "labels.csv"), "--variant", "magic"])
    assert exc.value.code == 2


# ------------------------------------------------------------------ upright re-read (D-028)
def _spy_rotations(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    seen: list[float] = []
    real = sidewall.build_views

    def spy(prepared: object, view_set: object = None, *, rotation_deg: float = 0.0) -> object:
        seen.append(rotation_deg)
        return real(prepared, view_set, rotation_deg=rotation_deg)  # type: ignore[arg-type]

    monkeypatch.setattr(sidewall, "build_views", spy)
    return seen


@pytest.mark.parametrize("turn", [0, 10, -15, -19])
def test_upright_strategy_makes_one_call_when_the_text_is_already_level(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, turn: int
) -> None:
    rotations = _spy_rotations(monkeypatch)
    _, client = _run(tmp_path, "overview_tiles_upright", [_read(turn=turn)] * 2)
    assert len(client.calls) == 1 and rotations == [0.0]


@pytest.mark.parametrize("turn", [90, -90, 180, -180, 35, -120])
def test_turned_text_gets_a_second_read_on_views_turned_by_that_angle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, turn: int
) -> None:
    rotations = _spy_rotations(monkeypatch)
    result, client = _run(tmp_path, "overview_tiles_upright", [_read(turn=turn), _read(turn=0)])
    assert len(client.calls) == 2 and rotations == [0.0, float(turn)]
    assert result.spec is not None and result.spec.width_mm == 205
    assert result.status is Status.OK  # two agreeing reads of different views corroborate each other


def test_rotated_upright_turns_clockwise_and_keeps_every_pixel() -> None:
    from PIL import Image

    from rodi.tyre.imageprep import rotated_upright

    img = Image.new("RGB", (400, 100), (0, 0, 0))
    img.putpixel((0, 0), (255, 0, 0))  # top-left marker
    turned = rotated_upright(img, 90)
    assert turned.size == (100, 400)
    assert turned.getpixel((99, 0)) == (255, 0, 0)  # clockwise: top-left goes to top-right
    slanted = rotated_upright(img, 35)
    assert slanted.width > 400 * 0.8 and slanted.height > 100  # canvas expanded, nothing cropped
    assert rotated_upright(img, 0) is img


def test_upright_read_wins_a_conflict_but_is_flagged_and_not_ok(tmp_path: Path) -> None:
    wrong = _read(size="205/65 R16 91V", turn=90)
    right = _read(size="205/55 R16 91V", turn=0)
    result, _ = _run(tmp_path, "overview_tiles_upright", [wrong, right])
    assert result.spec is not None and result.spec.aspect_ratio == 55
    assert any(f.code.value == "reads_disagree" for f in result.flags)
    assert result.status is not Status.OK


def test_upright_read_that_parses_nothing_keeps_the_first_read(tmp_path: Path) -> None:
    result, _ = _run(
        tmp_path, "overview_tiles_upright", [_read(turn=180), _read(size=None, dot=None, turn=0)]
    )
    assert result.spec is not None and result.spec.width_mm == 205


def test_failed_upright_call_keeps_the_first_read(tmp_path: Path) -> None:
    result, client = _run(tmp_path, "overview_tiles_upright", [_read(turn=90), "{not json", "{not json"])
    assert result.spec is not None and result.spec.width_mm == 205
    assert len(client.calls) >= 2


def test_null_rotation_means_no_second_read(tmp_path: Path) -> None:
    _, client = _run(tmp_path, "overview_tiles_upright", [_read(turn=None)] * 2)
    assert len(client.calls) == 1


def test_rotation_outside_the_schema_range_is_rejected() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _read(turn=270)
