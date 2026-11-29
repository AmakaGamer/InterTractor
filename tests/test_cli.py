"""Correction script behaviour (D-010): one JSON per element, never crash, deterministic."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rodi import cli
from rodi import services as services_mod
from rodi.contracts import PUBLIC_MODELS, FlagCode, Origin, Status, TreadResult, TyreCodeResult, TyrePosition
from rodi.errors import RodiError
from rodi.services import get_services


def run_cli(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, list[dict[str, object]]]:
    code = cli.main(argv)
    out = capsys.readouterr().out
    return code, [json.loads(line) for line in out.splitlines() if line.strip()]


def touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not really an image")
    return path


def test_level1_one_json_per_code_and_txt_lines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    codes = tmp_path / "codes.txt"
    codes.write_text("205/55 R16 91V\n\n225/45ZR17 94Y\n", encoding="utf-8")
    code, rows = run_cli(["1", "195/65 R15 91H", str(codes), "--mock"], capsys)
    assert code == 0
    assert [r["element_id"] for r in rows] == ["code_001", "codes_001", "codes_003"]
    assert rows[1]["transcription"] == "205/55 R16 91V"


def test_level3_groups_folders_and_filename_prefixes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    touch(tmp_path / "car" / "FL" / "1.jpg")
    touch(tmp_path / "car" / "FL" / "2.jpg")
    touch(tmp_path / "car" / "FR" / "1.jpg")
    loose = [touch(tmp_path / "RR_1.jpg"), touch(tmp_path / "RR_2.jpg")]
    code, rows = run_cli(["3", str(tmp_path / "car"), *map(str, loose), "--mock"], capsys)
    assert code == 0
    assert {r["element_id"]: r["source_files"] for r in rows} == {
        "FL": ["1.jpg", "2.jpg"],
        "FR": ["1.jpg"],
        "RR": ["RR_1.jpg", "RR_2.jpg"],
    }
    assert all(TreadResult.model_validate(r) for r in rows)


def test_out_dir_gets_one_file_per_element_plus_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    touch(tmp_path / "in" / "a.jpg")
    touch(tmp_path / "in" / "b.png")
    code, rows = run_cli(["2", str(tmp_path / "in"), "--out", str(tmp_path / "out"), "--mock"], capsys)
    assert code == 0
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["a.json", "b.json", "summary.json"]
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert summary["n_elements"] == len(rows) == 2


def test_one_crashing_element_does_not_stop_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = get_services(use_mocks=True)

    def boom(images: object, *, element_id: str, position: object = None) -> TreadResult:
        if element_id == "bad":
            raise RuntimeError("decoder exploded")
        return real.measure_tread(images, element_id=element_id, position=position)  # type: ignore[arg-type]

    patched = real.__class__(**{**real.__dict__, "measure_tread": boom, "mocked": frozenset()})
    monkeypatch.setattr(cli, "get_services", lambda use_mocks=None: patched)
    code, rows = run_cli(["3", str(touch(tmp_path / "bad.jpg")), str(touch(tmp_path / "good.jpg"))], capsys)
    assert code == 0
    by_id = {r["element_id"]: r for r in rows}
    assert by_id["bad"]["status"] == "error"
    assert "decoder exploded" in str(by_id["bad"]["reason"])
    assert by_id["good"]["status"] == "ok"


def test_output_is_deterministic(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    img = str(touch(tmp_path / "FL_1.jpg"))
    first = run_cli(["3", img, "--mock"], capsys)
    second = run_cli(["3", img, "--mock"], capsys)
    assert first == second


def test_missing_inputs_is_an_invocation_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["3"]) == 2
    assert cli.main(["3", str(tmp_path / "nope.jpg")]) == 2


def test_duplicate_element_ids_are_suffixed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    a, b = touch(tmp_path / "x" / "img.jpg"), touch(tmp_path / "y" / "img.jpg")
    _, rows = run_cli(["2", str(a), str(b), "--mock"], capsys)
    assert [r["element_id"] for r in rows] == ["img", "img_2"]


@pytest.mark.parametrize(
    ("element_id", "expected"),
    [("car1_FL", TyrePosition.FL), ("rr", TyrePosition.RR), ("front", None), ("FLAT", None)],
)
def test_position_is_inferred_from_element_id(element_id: str, expected: TyrePosition | None) -> None:
    assert cli.infer_position(element_id) == expected


def test_safe_id_strips_path_characters() -> None:
    assert cli.safe_id("../My Photo (1)") == "My_Photo_1"
    assert cli.safe_id("///") == "element"


def test_schema_export_writes_every_public_model(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["schema", "--out", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("*.schema.json"))) == len(PUBLIC_MODELS)


def test_services_fall_back_to_mocks_only_when_the_module_does_not_exist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_import(name: str) -> object:
        if name == "rodi.tread":
            raise ModuleNotFoundError("No module named 'cv2'", name="cv2")  # broken real module
        raise ModuleNotFoundError(f"No module named {name!r}", name=name)  # module not written yet

    monkeypatch.setattr(services_mod.importlib, "import_module", fake_import)
    services = get_services(use_mocks=False)
    assert "parse_tyre_code" in services.mocked
    assert "measure_tread" not in services.mocked
    with pytest.raises(RodiError, match="cv2"):
        services.measure_tread([], element_id="FL")


def test_unimplemented_level_without_mock_gives_errors_not_fake_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "get_services", lambda use_mocks=None: get_services(use_mocks=True))
    code, rows = run_cli(["3", str(touch(tmp_path / "FL_1.jpg"))], capsys)
    assert code == 0
    assert rows[0]["status"] == "error"
    assert "not implemented" in str(rows[0]["reason"])


def ids_for(level: str, inputs: list[Path], capsys: pytest.CaptureFixture[str]) -> dict[str, list[str]]:
    _, rows = run_cli([level, *map(str, inputs), "--mock"], capsys)
    return {str(r["element_id"]): list(r["source_files"]) for r in rows}  # type: ignore[call-overload]


def test_l3_flat_folder_is_grouped_by_prefix(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for name in ["FL_1.jpg", "FL_2.jpg", "FR_1.jpg", "RL_inner.jpg", "RL_centre.jpg", "RL_outer.jpg"]:
        touch(tmp_path / "set" / name)
    assert ids_for("3", [tmp_path / "set"], capsys) == {
        "FL": ["FL_1.jpg", "FL_2.jpg"],
        "FR": ["FR_1.jpg"],
        "RL": ["RL_centre.jpg", "RL_inner.jpg", "RL_outer.jpg"],
    }


def test_l3_numbered_tyres_are_not_merged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for i in range(1, 6):
        touch(tmp_path / "set" / f"tyre_{i:02d}.jpg")
    assert len(ids_for("3", [tmp_path / "set"], capsys)) == 5


def test_l3_nested_folders_join_the_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for car in ("car1", "car2"):
        touch(tmp_path / "set" / car / "FL" / "1.jpg")
    touch(tmp_path / "set" / "car1" / "FL" / "._1.jpg")  # macOS AppleDouble junk
    touch(tmp_path / "set" / ".hidden" / "x.jpg")
    assert ids_for("3", [tmp_path / "set"], capsys) == {"car1_FL": ["1.jpg"], "car2_FL": ["1.jpg"]}


def test_dedupe_never_reuses_an_existing_id(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    files = [
        touch(tmp_path / "a" / "FL.jpg"),
        touch(tmp_path / "a" / "FL_2.jpg"),
        touch(tmp_path / "b" / "FL.jpg"),
    ]
    assert list(ids_for("2", files, capsys)) == ["FL", "FL_2", "FL_3"]


def test_l1_txt_with_bom_or_latin1_does_not_crash(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bom = tmp_path / "bom.txt"
    bom.write_bytes("\ufeff205/55R16 91V\n".encode())
    latin = tmp_path / "latin.txt"
    latin.write_bytes("195/65 R15 91H \xe9\n".encode("latin-1"))
    code, rows = run_cli(["1", str(bom), str(latin), "--mock"], capsys)
    assert code == 0
    assert rows[0]["transcription"] == "205/55R16 91V"
    assert len(rows) == 2


def test_committed_json_schemas_are_up_to_date(tmp_path: Path) -> None:
    """docs/schema/ feeds the Flutter app; regenerate with `python -m rodi.cli schema` after a contract change."""
    committed = Path(__file__).resolve().parents[1] / "docs" / "schema"
    cli.export_schemas(tmp_path)
    for fresh in tmp_path.iterdir():
        assert (committed / fresh.name).read_text() == fresh.read_text(), f"{fresh.name} is stale"


# --- L1 with the real parser (no --mock) ---------------------------------------------------------------------


def test_registry_serves_real_l1_parser_and_real_l2_reader() -> None:
    services = get_services(use_mocks=False)
    assert "parse_tyre_code" not in services.mocked
    assert "read_sidewall" not in services.mocked


def test_level1_real_parser_writes_one_json_per_element_and_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    code, rows = run_cli(["1", "205/55 R16 91V", "garbage", "--out", str(out)], capsys)
    assert code == 0
    assert sorted(p.name for p in out.iterdir()) == ["code_001.json", "code_002.json", "summary.json"]
    results = [TyreCodeResult.model_validate_json(p.read_text()) for p in sorted(out.glob("code_*.json"))]
    good, bad = results
    assert good.status is Status.OK
    assert good.spec is not None and good.spec.load_kg == 615 and good.spec.speed_kmh == 240
    assert bad.status is Status.UNMEASURABLE and bad.reason
    for result in results:
        assert result.meta.method == "l1_parser"
        assert result.origin is Origin.AUTO
        assert FlagCode.MOCK_DATA not in {f.code for f in result.flags}
    assert json.loads((out / "summary.json").read_text())["n_elements"] == 2
    assert [r["element_id"] for r in rows] == ["code_001", "code_002"]


def test_level1_real_parser_txt_file_skips_blank_lines_and_is_deterministic(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    codes = tmp_path / "tyres.txt"
    codes.write_text("205/55 R16 91V\n\n   \n225/45ZR17 94Y\nnot a tyre\n", encoding="utf-8")
    code, rows = run_cli(["1", str(codes)], capsys)
    assert code == 0
    assert [r["element_id"] for r in rows] == ["tyres_001", "tyres_004", "tyres_005"]
    assert [r["status"] for r in rows] == ["ok", "ok", "unmeasurable"]
    code2, rows2 = run_cli(["1", str(codes)], capsys)
    assert code2 == 0
    assert rows2 == rows


# --- L2 with the real reader, no provider configured ---------------------------------------------------------


def test_level2_without_api_key_writes_error_json_and_exits_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from PIL import Image

    from rodi.config import get_settings

    monkeypatch.chdir(tmp_path)  # a stray .env in the repo root must not leak into this test
    for var in ("GEMINI_API_KEY", "OPENAI_API_KEY", "RODI_VLM_MODEL", "RODI_USE_MOCKS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("RODI_VLM_PROVIDER", "gemini")
    get_settings.cache_clear()
    try:
        photos = tmp_path / "photos"
        photos.mkdir()
        for i, name in enumerate(("front.jpg", "rear.jpg")):
            rng = __import__("numpy").random.default_rng(i)
            pixels = rng.integers(0, 255, (400, 600, 3), dtype="uint8")
            Image.fromarray(pixels).save(photos / name, quality=90)
        out = tmp_path / "out"
        code, _rows = run_cli(["2", str(photos), "--out", str(out)], capsys)
    finally:
        get_settings.cache_clear()
    assert code == 0
    files = sorted(out.glob("*.json"))
    assert len(files) == 3  # 2 elements + summary.json
    results = [TyreCodeResult.model_validate_json(p.read_text()) for p in files if p.name != "summary.json"]
    assert len(results) == 2
    for result in results:
        assert result.status is Status.ERROR and result.level == 2 and result.spec is None
        assert FlagCode.LLM_FAILED in {f.code for f in result.flags}
        assert result.reason and "not available" in result.reason


def _synthetic_video(path: Path, duration_s: float = 10.0, fps: int = 10) -> Path:
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (480, 320))
    for i in range(int(duration_s * fps)):
        rng = np.random.default_rng(i // 5)  # a new scene every 0.5 s
        small = rng.integers(0, 256, (40, 60), dtype=np.uint8)
        writer.write(
            cv2.cvtColor(cv2.resize(small, (480, 320), interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
        )
    writer.release()
    return path


def test_level5_unusable_video_writes_unmeasurable_json_and_exits_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(b"definitely not an mp4" * 50)
    code, rows = run_cli(["5", str(bad)], capsys)
    assert code == 0
    assert len(rows) == 1
    assert rows[0]["level"] == 5 and rows[0]["status"] == "unmeasurable" and rows[0]["reason"]


def test_level5_model_failure_writes_error_json_and_exits_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import rodi.damage.walkaround as wk
    from rodi.config import Settings
    from rodi.contracts import WalkaroundResult
    from rodi.llm import FakeLLMClient

    settings = Settings(_env_file=None, output_dir=tmp_path / "artefacts")  # type: ignore[call-arg]
    monkeypatch.setattr(wk, "get_settings", lambda: settings)
    monkeypatch.setattr(wk, "default_client", FakeLLMClient)  # no queued answers: every call fails
    video = _synthetic_video(tmp_path / "car.mp4")
    out = tmp_path / "out"
    code, rows = run_cli(["5", str(video), "--out", str(out)], capsys)
    assert code == 0
    result = WalkaroundResult.model_validate_json((out / f"{rows[0]['element_id']}.json").read_text())
    assert result.status is Status.ERROR
    assert FlagCode.LLM_FAILED in {f.code for f in result.flags}
    assert result.video is None and result.damages == []


def test_missing_path_among_existing_inputs_is_an_error_row_and_exit_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    real = touch(tmp_path / "real.jpg")
    code, rows = run_cli(["2", str(real), str(tmp_path / "ghost.jpg"), "--mock"], capsys)
    assert code == 0
    by_id = {r["element_id"]: r for r in rows}
    assert by_id["ghost"]["status"] == "error"
    assert str(by_id["ghost"]["reason"]).startswith("input not found:")
    assert by_id["real"]["status"] != "error"


# --- D-043: zone of each tread photo -------------------------------------------------


@pytest.mark.parametrize(
    ("name", "zone"),
    [
        ("inner.jpg", "inner"),
        ("FL_centre.png", "centre"),
        ("FL-center.jpg", "centre"),
        ("FL_mid.jpg", "centre"),
        ("set_FL_out.jpg", "outer"),
        ("Exterior.JPG", "outer"),
        ("FL_1.jpg", None),
        ("FL_a.jpg", None),
        ("tyre_01.jpg", None),
        ("FL_inner_2.jpg", None),  # the zone must be the last token
    ],
)
def test_tread_zone_of_reads_the_last_name_token(name: str, zone: str | None) -> None:
    found = cli.tread_zone_of(Path(name))
    assert (found.value if found else None) == zone


def _recording_services(
    monkeypatch: pytest.MonkeyPatch,
) -> list[dict[str, object]]:
    """Patch the CLI's services; record the keyword arguments of every measure_tread call."""
    real = get_services(use_mocks=True)
    calls: list[dict[str, object]] = []

    def record(images: object, **kwargs: object) -> TreadResult:
        calls.append(kwargs)
        return real.measure_tread(images, **kwargs)  # type: ignore[arg-type]

    patched = real.__class__(**{**real.__dict__, "measure_tread": record, "mocked": frozenset()})
    monkeypatch.setattr(cli, "get_services", lambda use_mocks=None: patched)
    return calls


def test_level3_passes_one_zone_per_tagged_photo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _recording_services(monkeypatch)
    for name in ("inner.jpg", "centre.jpg", "outer.jpg"):
        touch(tmp_path / "RL" / name)
    code, rows = run_cli(["3", str(tmp_path)], capsys)
    assert code == 0 and [r["element_id"] for r in rows] == ["RL"]
    zones = calls[0]["zones"]
    assert [z.value for z in zones] == ["centre", "inner", "outer"]  # type: ignore[attr-defined]  # sorted files


def test_level3_untagged_photos_are_called_without_zones(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measurers predating D-043 have no ``zones`` argument: untagged tyres must not send it."""
    calls = _recording_services(monkeypatch)
    run_cli(["3", str(touch(tmp_path / "FL_1.jpg"))], capsys)
    assert "zones" not in calls[0]


def test_level3_mixed_tags_send_none_for_the_untagged_photo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _recording_services(monkeypatch)
    touch(tmp_path / "FL" / "FL_inner.jpg")
    touch(tmp_path / "FL" / "FL_2.jpg")
    run_cli(["3", str(tmp_path)], capsys)
    zones = calls[0]["zones"]
    assert [z.value if z else None for z in zones] == [None, "inner"]  # type: ignore[attr-defined]


def test_level3_folder_named_like_its_photo_prefix_is_not_doubled(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for zone in ("inner", "centre", "outer"):
        touch(tmp_path / "l3" / "FL" / f"FL_{zone}.jpg")
    touch(tmp_path / "l3" / "car1" / "FR_1.jpg")
    _, rows = run_cli(["3", str(tmp_path / "l3"), "--mock"], capsys)
    assert sorted(r["element_id"] for r in rows) == ["FL", "car1_FR"]
