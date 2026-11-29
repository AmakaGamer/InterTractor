"""Spanish texts of the L5 intake sheet ("Hoja de recepción"); single source for PDF, JSON and the app preview.

Spanish only (D-006 reference sheets are Spanish). Kept apart from ``strings.py`` so the es/ca parity tests of
the L4 report stay valid. ``mock_banner`` is shared with L4: use ``rodi.report.strings.t("es", "mock_banner")``.
"""

from __future__ import annotations

from typing import Final

TEXTS: Final[dict[str, str]] = {
    "title": "Hoja de recepción del vehículo",
    "workshop_default": "Tu taller",
    "plate": "Matrícula",
    "date": "Fecha",
    "vehicle": "Vehículo",
    "colour": "Color",
    "order_number": "Nº de orden",
    "mileage": "Kilómetros",
    "customer": "Cliente",
    "centre": "Centro",
    "missing_value": "—",
    "mileage_value": "{km} km",
    "sec_summary": "Resumen",
    "sec_detail": "Detalle de desperfectos",
    "sec_conformity": "Conformidad del cliente",
    "summary_some": "En la revisión de entrada se han registrado {n_text}: {split}.",
    "summary_none": "En la revisión de entrada no se han apreciado desperfectos en el vehículo.",
    "summary_none_partial": "No se han apreciado desperfectos en las zonas revisadas.",
    "summary_inconclusive": (
        "La revisión automática ha sido poco concluyente: conviene revisar el vehículo en persona."
    ),
    "damage_one": "1 desperfecto",
    "damage_many": "{n} desperfectos",
    "confirmed_one": "1 confirmado",
    "confirmed_many": "{n} confirmados",
    "pending_one": "1 pendiente de verificar",
    "pending_many": "{n} pendientes de verificar",
    "and": "{a} y {b}",
    "col_number": "Nº",
    "col_zone": "Zona",
    "col_damage": "Desperfecto",
    "col_status": "Estado",
    "status_confirmed": "Confirmado",
    "status_pending": "Pendiente de verificar",
    "clean_line": "Sin daños apreciables en: {zones}.",
    "unseen_line": "No se ha podido revisar: {zones}.",
    "discarded_one": "1 detección descartada por recepción (nº {numbers}).",
    "discarded_many": "{n} detecciones descartadas por recepción (nº {numbers}).",
    "no_pin_note": "Sin posición en el diagrama: nº {numbers}.",
    "legend_confirmed": "Confirmado",
    "legend_pending": "Pendiente de verificar",
    "diagram_front": "Delante",
    "diagram_rear": "Detrás",
    "diagram_left": "Izq.",
    "diagram_right": "Dcha.",
    "description": "Descripción",
    "severity_label": "Gravedad",
    "severity_minor": "Leve",
    "severity_moderate": "Moderada",
    "severity_severe": "Importante",
    "reliability_label": "Fiabilidad de la detección",
    "reliability_high": "Alta",
    "reliability_medium": "Media",
    "reliability_low": "Baja",
    "reliability_accepted": "Confirmada por recepción",
    "reliability_manual": "Añadido por recepción",
    "seen_range": "Visible en el vídeo: {ranges}",
    "seen_more": "{ranges} y en otros tramos",
    "seen_whole": "Visible durante todo el vídeo",
    "status_line": "Estado: {status}",
    "pending_explain": "No es concluyente: se comprobará en persona con el cliente.",
    "review_note": "Nota de recepción: {text}",
    "img_overview": "Vista general",
    "img_crop": "Detalle ampliado",
    "img_missing": "Imagen no disponible",
    "img_no_box": "Ubicación exacta sin confirmar · ver plano",
    "hero_caption": "Vista general del vehículo",
    "conf_intro": (
        "El cliente declara haber revisado, junto con el personal de recepción, "
        "el estado del vehículo descrito en esta hoja."
    ),
    "tick_1": "Estoy conforme con el estado del vehículo descrito en esta hoja.",
    "tick_2": (
        "Entiendo que los puntos «Pendiente de verificar» se comprobarán en persona "
        "antes de darlos por confirmados."
    ),
    "observations": "Observaciones del cliente",
    "customer_signature": "Firma del cliente",
    "reception": "Recepción",
    "attended_by": "Atendido por",
    "signature": "Firma",
    "name": "Nombre",
    "signed_at": "Fecha y hora",
    "unsigned": "Pendiente de firma",
    "stale": "La hoja ha cambiado después de la firma: hace falta firmar de nuevo.",
    "footer_auto": (
        "Hoja generada automáticamente a partir de la revisión de entrada. "
        "Los puntos «Pendiente de verificar» no están confirmados. No sustituye a un peritaje."
    ),
    "page": "Página {n} de {total}",
}


def ti(key: str, **kw: object) -> str:
    """Spanish intake-sheet text for ``key``, formatted with ``kw``.

    Raises KeyError for an unknown key or a missing placeholder (never a silently wrong sheet).
    """
    text = TEXTS[key]
    return text.format(**kw) if kw or "{" in text else text
