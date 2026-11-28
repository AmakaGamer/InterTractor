"""Tests for rodi.report.strings and the bundled report font."""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

from rodi.report import strings
from rodi.report.strings import Lang, UnknownStringKeyError, UnsupportedLanguageError, t

FONT_DIR = Path(strings.__file__).parent / "assets" / "fonts"
_PLACEHOLDER = re.compile(r"\{(\w*)\}")


def test_key_parity_and_nonempty() -> None:
    for key, (es, ca) in strings._TABLE.items():
        assert es.strip() and ca.strip(), key
    assert len(strings.all_keys()) > 40


def test_placeholders_match_between_languages() -> None:
    for key, (es, ca) in strings._TABLE.items():
        assert set(_PLACEHOLDER.findall(es)) == set(_PLACEHOLDER.findall(ca)), key


@pytest.mark.parametrize(
    ("lang", "terms"),
    [
        (Lang.CA, ["Il·legal", "Canviar", "Planificar", "Correcte"]),
        (Lang.ES, ["Ilegal", "Cambiar", "Planificar", "Correcto"]),
    ],
)
def test_slide_terms_exact(lang: Lang, terms: list[str]) -> None:
    got = [t(lang, k) for k in ("cat_illegal", "cat_change", "cat_plan", "cat_ok")]
    assert got == [terms[0], terms[1], terms[2], terms[3]]


def test_formatting_and_lang_parsing() -> None:
    assert t("es", "age_years", n=7) == "7 años"
    assert t(" CA ", "load_speed", kg=615, kmh=240).startswith("Suporta fins a 615 kg")
    assert strings.fmt_mm(4.25) == "4,2 mm" or strings.fmt_mm(4.25) == "4,3 mm"
    assert strings.fmt_decimal(1.6) == "1,6"


def test_no_unformatted_braces_without_args() -> None:
    for key in strings.all_keys():
        for lg in Lang:
            if not _PLACEHOLDER.search(t(lg, key, n=1, kg=1, kmh=1, pos="x")):
                continue
            pytest.fail(f"{key}/{lg} still has placeholder after formatting")


def test_invalid_inputs_rejected() -> None:
    with pytest.raises(UnsupportedLanguageError):
        t("fr", "title")
    with pytest.raises(UnsupportedLanguageError):
        strings.parse_lang("")
    with pytest.raises(UnknownStringKeyError):
        t("es", "nope")
    with pytest.raises(KeyError):
        t("es", "age_years")  # missing {n}


@pytest.mark.parametrize("name", ["DejaVuSans.ttf", "DejaVuSans-Bold.ttf"])
def test_font_files_valid_ttf(name: str) -> None:
    path = FONT_DIR / name
    assert path.is_file(), f"{name} missing (bundle DejaVu Sans)"
    assert path.read_bytes()[:4] in (b"\x00\x01\x00\x00", b"true")


def test_font_renders_accents_in_pdf() -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_font("DejaVu", "", str(FONT_DIR / "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", str(FONT_DIR / "DejaVuSans-Bold.ttf"))
    pdf.add_page()
    pdf.set_font("DejaVu", "", 12)
    pdf.cell(0, 10, "ñ à ç · Il·legal")
    pdf.set_font("DejaVu", "B", 12)
    pdf.cell(0, 10, "ñ à ç · Il·legal")
    buf = io.BytesIO(pdf.output())
    assert buf.getvalue().startswith(b"%PDF")


def test_licence_present() -> None:
    assert (FONT_DIR / "LICENSE-DejaVu.txt").is_file()


@pytest.mark.parametrize(("lang", "text"), [("es", "Rueda de repuesto"), ("ca", "Roda de recanvi")])
def test_spare_position_is_localised(lang: str, text: str) -> None:
    assert t(lang, "pos_SPARE") == text
    assert "SPARE" not in t(lang, "pos_short_SPARE")
