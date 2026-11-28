"""Spanish / Catalan customer-report strings (L4).

Pure table + helpers: no I/O. Decimal separator is a comma in both languages.
Slide terms (Correcte/Planificar/Canviar/Il·legal and ES equivalents) are exact.
"""

from __future__ import annotations

from enum import StrEnum


class Lang(StrEnum):
    ES = "es"
    CA = "ca"


class UnsupportedLanguageError(ValueError):
    """Raised when a language other than es/ca is requested."""


class UnknownStringKeyError(KeyError):
    """Raised when a string key is not in the table."""


def parse_lang(value: str | Lang) -> Lang:
    """Return the Lang for 'es'/'ca' (case/space-insensitive); reject anything else."""
    if isinstance(value, Lang):
        return value
    try:
        return Lang(str(value).strip().lower())
    except ValueError:
        raise UnsupportedLanguageError(
            f"Unsupported language {value!r}; expected one of {[x.value for x in Lang]}"
        ) from None


_POSITIONS: dict[str, tuple[str, str]] = {
    "pos_FL": ("Delantera izquierda", "Davantera esquerra"),
    "pos_FR": ("Delantera derecha", "Davantera dreta"),
    "pos_RL": ("Trasera izquierda", "Posterior esquerra"),
    "pos_RR": ("Trasera derecha", "Posterior dreta"),
    "pos_SPARE": ("Rueda de repuesto", "Roda de recanvi"),
}

# key -> (es, ca)
_TABLE: dict[str, tuple[str, str]] = {
    "title": ("Informe de neumáticos", "Informe de pneumàtics"),
    "date": ("Fecha", "Data"),
    "plate": ("Matrícula", "Matrícula"),
    "mock_banner": (
        "DATOS DE PRUEBA - no válido para el cliente",
        "DADES DE PROVA - no vàlid per al client",
    ),
    "cat_ok": ("Correcto", "Correcte"),
    "cat_plan": ("Planificar", "Planificar"),
    "cat_change": ("Cambiar", "Canviar"),
    "cat_illegal": ("Ilegal", "Il·legal"),
    "cat_unmeasured": ("No medido", "No mesurat"),
    "unmeasurable": (
        "No se ha podido medir - revisar en el taller",
        "No s'ha pogut mesurar - revisar al taller",
    ),
    "missing_tyre": ("Rueda no revisada", "Roda no revisada"),
    "rec_title": ("Recomendación", "Recomanació"),
    "axle_front": ("Eje delantero", "Eix davanter"),
    "axle_rear": ("Eje trasero", "Eix posterior"),
    "rec_none": ("Todo correcto en este eje", "Tot correcte en aquest eix"),
    "rec_plan": (
        "Planifique el cambio de las dos ruedas",
        "Planifiqueu el canvi de les dues rodes",
    ),
    "rec_replace": ("Cambie las dos ruedas del eje", "Canvieu les dues rodes de l'eix"),
    "rec_replace_now": (
        "Cambio inmediato: por debajo del mínimo legal",
        "Canvi immediat: per sota del mínim legal",
    ),
    # Doubtful illegal reading: hedged but still safe-side (do not drive until checked).
    "rec_replace_now_verify": (
        "Puede estar por debajo del mínimo legal: no circule hasta comprobarlo en el taller",
        "Pot estar per sota del mínim legal: no circuleu fins a comprovar-ho al taller",
    ),
    "rec_missing_tyre": (
        "Falta medir la rueda {pos}: revísela en el taller",
        "Falta mesurar la roda {pos}: reviseu-la al taller",
    ),
    "rec_pair_note": (
        "Se cambian por parejas para que el coche frene y agarre igual",
        "Es canvien per parelles perquè el cotxe freni i agafi igual",
    ),
    "rec_verify": (
        "Por verificar en el taller antes de decidir",
        "Per verificar al taller abans de decidir",
    ),
    "rec_no_data": (
        "Sin datos suficientes en este eje",
        "Sense dades suficients en aquest eix",
    ),
    "col_tyre": ("Rueda", "Roda"),
    "col_depth": ("Profundidad", "Profunditat"),
    "col_state": ("Estado", "Estat"),
    "col_reliability": ("Fiabilidad", "Fiabilitat"),
    "col_size": ("Medida", "Mida"),
    "col_age": ("Edad", "Edat"),
    **_POSITIONS,
    "pos_short_FL": ("DI", "DE"),
    "pos_short_FR": ("DD", "DD"),
    "pos_short_RL": ("TI", "PE"),
    "pos_short_RR": ("TD", "PD"),
    "pos_short_SPARE": ("REP", "REC"),
    "rel_measured": ("Medido", "Mesurat"),
    "rel_estimated": ("Estimado", "Estimat"),
    "rel_verify": ("Por verificar", "Per verificar"),
    "rel_manual": ("Introducido a mano", "Introduït a mà"),
    "age_years": ("{n} años", "{n} anys"),
    "age_old": (
        "Neumático de 6 años o más: conviene que lo revise un profesional "
        "(consejo, no es una obligación legal)",
        "Pneumàtic de 6 anys o més: convé que el revisi un professional (consell, no és una obligació legal)",
    ),
    "age_old_verify": (
        "Posiblemente de 6 años o más (por verificar): conviene que lo revise un profesional "
        "(consejo, no es una obligación legal)",
        "Possiblement de 6 anys o més (per verificar): convé que el revisi un professional "
        "(consell, no és una obligació legal)",
    ),
    "verify_suffix": ("(por verificar)", "(per verificar)"),
    "age_unknown": ("Fecha de fabricación no legible", "Data de fabricació no llegible"),
    "load_speed": (
        "Soporta hasta {kg} kg por rueda y hasta {kmh} km/h",
        "Suporta fins a {kg} kg per roda i fins a {kmh} km/h",
    ),
    "age_na": ("Edad no disponible", "Edat no disponible"),
    "size_unread": ("No leído", "No llegit"),
    "size_load": ("carga máx. {kg} kg", "càrrega màx. {kg} kg"),
    "size_speed": ("hasta {kmh} km/h", "fins a {kmh} km/h"),
    "size_speed_over": ("más de {kmh} km/h", "més de {kmh} km/h"),
    "wear_inner": (
        "Desgaste mayor en el borde interior: puede indicar problema de alineación",
        "Desgast més gran a la vora interior: pot indicar problema d'alineació",
    ),
    "wear_outer": (
        "Desgaste mayor en el borde exterior: puede indicar problema de alineación",
        "Desgast més gran a la vora exterior: pot indicar problema d'alineació",
    ),
    "wear_both": (
        "Desgaste en ambos bordes: puede indicar presión baja",
        "Desgast a les dues vores: pot indicar pressió baixa",
    ),
    "wear_centre": (
        "Desgaste en el centro: puede indicar presión alta",
        "Desgast al centre: pot indicar pressió alta",
    ),
    "legend_title": ("Qué significa cada color", "Què significa cada color"),
    "legend_ok": ("Correcto: 4,0 mm o más", "Correcte: 4,0 mm o més"),
    "legend_plan": ("Planificar: entre 3,0 y 4,0 mm", "Planificar: entre 3,0 i 4,0 mm"),
    "legend_change": ("Cambiar: entre 1,6 y 3,0 mm", "Canviar: entre 1,6 i 3,0 mm"),
    "legend_illegal": (
        "Ilegal: menos de 1,6 mm (mínimo legal)",
        "Il·legal: menys d'1,6 mm (mínim legal)",
    ),
    "legend_conf": (
        "Medido: lectura clara. Estimado: lectura aproximada. Por verificar: confírmelo en el taller.",
        "Mesurat: lectura clara. Estimat: lectura aproximada. Per verificar: confirmeu-ho al taller.",
    ),
    "footer_default": (
        "Informe orientativo; la decisión final la toma el taller tras revisar el vehículo.",
        "Informe orientatiu; la decisió final la pren el taller després de revisar el vehicle.",
    ),
    "notes_title": ("Notas", "Notes"),
    "footer_auto": (
        "Informe generado automáticamente; los valores marcados 'Por verificar' deben comprobarse en el taller.",
        "Informe generat automàticament; els valors marcats 'Per verificar' s'han de comprovar al taller.",
    ),
    "default_workshop": ("Tu taller", "El teu taller"),
    "lang_toggle": ("Español / Català", "Español / Català"),
}

_INDEX = {Lang.ES: 0, Lang.CA: 1}


def all_keys() -> frozenset[str]:
    """All known string keys."""
    return frozenset(_TABLE)


def t(lang: str | Lang, key: str, **kw: object) -> str:
    """Return the string for ``key`` in ``lang``, formatted with ``kw``.

    Raises UnsupportedLanguageError / UnknownStringKeyError; a missing placeholder
    argument raises KeyError (never a silently wrong report).
    """
    lg = parse_lang(lang)
    try:
        text = _TABLE[key][_INDEX[lg]]
    except KeyError:
        raise UnknownStringKeyError(key) from None
    return text.format(**kw) if kw or "{" in text else text


def fmt_decimal(value: float, decimals: int = 1) -> str:
    """Format a number with a decimal comma (es/ca), e.g. 3.14159 -> '3,1'."""
    return f"{value:.{decimals}f}".replace(".", ",")


def fmt_mm(value_mm: float, decimals: int = 1) -> str:
    """Format a depth in millimetres with a decimal comma, e.g. '4,2 mm'."""
    return f"{fmt_decimal(value_mm, decimals)} mm"
