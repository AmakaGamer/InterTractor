"""Tests for the L5 zone vocabulary (invented strings built from the documented vocabulary, no RODI text)."""

from __future__ import annotations

import pytest

from rodi.contracts import CarPart, CarZone, DamageType, Side
from rodi.damage.zones import (
    CANONICAL_ZONES,
    DAMAGE_FAMILY,
    DAMAGE_LABEL_ES,
    DETAILS_ES,
    DIAGRAM_POINTS,
    PART_LABEL_ES,
    PART_NEIGHBOURS,
    DamageFamily,
    diagram_point,
    parse_damage_es,
    parse_zone_es,
    parts_compatible,
    sides_compatible,
    zone_label_es,
)


def _z(part: CarPart, side: Side | None = None, detail: str | None = None) -> CarZone:
    return CarZone(part=part, side=side, detail_es=detail)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Paragolpes delantero", [_z(CarPart.FRONT_BUMPER)]),
        ("Paragolpes trasero", [_z(CarPart.REAR_BUMPER)]),
        (
            "Paragolpes delantero, esquina izq.",
            [_z(CarPart.FRONT_BUMPER, Side.LEFT, "esquina")],
        ),
        (
            "Paragolpes trasero, esquina dcha.",
            [_z(CarPart.REAR_BUMPER, Side.RIGHT, "esquina")],
        ),
        ("Paragolpes trasero, centro", [_z(CarPart.REAR_BUMPER, Side.CENTRE, "centro")]),
        ("Paragolpes delantero, frontal", [_z(CarPart.FRONT_BUMPER, Side.CENTRE)]),
        (
            "Paragolpes trasero, parte baja derecha",
            [_z(CarPart.REAR_BUMPER, Side.RIGHT, "parte baja")],
        ),
        ("Puerta delantera izquierda", [_z(CarPart.FRONT_DOOR, Side.LEFT)]),
        ("Puerta trasera derecha, zona baja", [_z(CarPart.REAR_DOOR, Side.RIGHT, "parte baja")]),
        ("PUERTA TRASERA DERECHA", [_z(CarPart.REAR_DOOR, Side.RIGHT)]),
        ("Aleta delantera izquierda", [_z(CarPart.FRONT_WING, Side.LEFT)]),
        ("Aleta trasera derecha", [_z(CarPart.REAR_WING, Side.RIGHT)]),
        ("Portón trasero", [_z(CarPart.TAILGATE)]),
        ("Capó", [_z(CarPart.BONNET)]),
        ("Techo (entero)", [_z(CarPart.ROOF, None, "entero")]),
        ("Borde del techo, lado izquierdo", [_z(CarPart.ROOF_EDGE, Side.LEFT)]),
        ("Llanta delantera derecha", [_z(CarPart.FRONT_WHEEL, Side.RIGHT)]),
        ("Rueda trasera izquierda", [_z(CarPart.REAR_WHEEL, Side.LEFT)]),
        ("Ambos faros delanteros", [_z(CarPart.HEADLIGHT, Side.BOTH)]),
        ("Faros", [_z(CarPart.HEADLIGHT, Side.BOTH)]),
        ("Faro izquierdo", [_z(CarPart.HEADLIGHT, Side.LEFT)]),
        ("Retrovisores (los dos)", [_z(CarPart.MIRROR, Side.BOTH)]),
        ("Retrovisor derecho", [_z(CarPart.MIRROR, Side.RIGHT)]),
        ("Bajo de puerta / estribo izquierdo", [_z(CarPart.SILL, Side.LEFT)]),
        ("Estribo derecho", [_z(CarPart.SILL, Side.RIGHT)]),
        ("Boca de combustible", [_z(CarPart.FUEL_FLAP)]),
        ("Piloto trasero derecho", [_z(CarPart.TAILLIGHT, Side.RIGHT)]),
        ("Parabrisas", [_z(CarPart.WINDSCREEN)]),
    ],
)
def test_vocabulary_term_parses(text: str, expected: list[CarZone]) -> None:
    assert parse_zone_es(text) == expected


def test_multi_part_cell_with_shared_side_and_clause_after_junto() -> None:
    zones = parse_zone_es("Zona trasera derecha (portón/paragolpes junto al piloto)")
    assert zones == [
        _z(CarPart.TAILGATE, Side.RIGHT, "junto al piloto"),
        _z(CarPart.REAR_BUMPER, Side.RIGHT, "junto al piloto"),
    ]


def test_side_words_after_junto_do_not_leak_into_the_zone() -> None:
    zones = parse_zone_es("Capó junto al faro izquierdo")
    assert [z.part for z in zones] == [CarPart.BONNET]
    assert zones[0].side is None
    assert zones[0].detail_es == "junto al faro"


def test_left_and_right_together_means_both() -> None:
    assert parse_zone_es("Aleta delantera izquierda y derecha")[0].side is Side.BOTH


def test_accents_and_case_are_irrelevant() -> None:
    assert parse_zone_es("PORTON TRASERO") == parse_zone_es("Portón trasero")


@pytest.mark.parametrize("text", ["", "   ", "zona trasera derecha", "algo raro", "123", "Paragolpes"])
def test_unrecognisable_or_ambiguous_text_gives_no_zone(text: str) -> None:
    assert parse_zone_es(text) == []


def test_parse_zone_never_fails_on_odd_input() -> None:
    assert parse_zone_es("\x00\n\t(((/// ,,, junto") == []


@pytest.mark.parametrize(
    ("text", "families"),
    [
        ("Rozadura en la chapa", [DamageFamily.SURFACE]),
        ("Rayada vertical", [DamageFamily.SURFACE]),
        ("Picotazos pequeños", [DamageFamily.CHIP]),
        ("Pequeños impactos repartidos", [DamageFamily.CHIP]),
        ("Posible abolladura", [DamageFamily.DEFORMATION]),
        ("Golpe fuerte", [DamageFamily.DEFORMATION]),
        ("Grieta o pieza desencajada", [DamageFamily.DEFORMATION]),
        ("Pintura quemada por el sol", [DamageFamily.PAINT]),
        ("Pintura desconchada", [DamageFamily.PAINT]),
        ("Ópticas amarillentas", [DamageFamily.PAINT]),
        ("Le falta el tapacubos", [DamageFamily.MISSING_PART]),
        ("Rozaduras o pintura levantada", [DamageFamily.SURFACE, DamageFamily.PAINT]),
        ("Todo perfecto", []),
        ("", []),
    ],
)
def test_parse_damage_es(text: str, families: list[DamageFamily]) -> None:
    assert parse_damage_es(text) == families


def test_every_enum_member_has_labels_and_family() -> None:
    assert set(PART_LABEL_ES) == set(CarPart)
    assert set(DAMAGE_LABEL_ES) == set(DamageType)
    assert set(DAMAGE_FAMILY) == set(DamageType)
    assert set(PART_NEIGHBOURS) == set(CarPart)


def test_details_used_by_parser_are_declared() -> None:
    for text in ("esquina", "parte baja", "paso de rueda", "maneta", "centro", "entero"):
        assert text in DETAILS_ES


def test_neighbours_are_symmetric_irreflexive_and_match_the_plan() -> None:
    for part, others in PART_NEIGHBOURS.items():
        assert part not in others
        for other in others:
            assert part in PART_NEIGHBOURS[other]
    assert parts_compatible(CarPart.FRONT_BUMPER, CarPart.HEADLIGHT)
    assert parts_compatible(CarPart.REAR_DOOR, CarPart.REAR_WING)
    assert parts_compatible(CarPart.REAR_WING, CarPart.FUEL_FLAP)
    assert parts_compatible(CarPart.ROOF, CarPart.ROOF)
    assert not parts_compatible(CarPart.BONNET, CarPart.REAR_BUMPER)
    assert not parts_compatible(CarPart.FRONT_DOOR, CarPart.REAR_WING)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (Side.LEFT, Side.LEFT, True),
        (Side.LEFT, Side.RIGHT, False),
        (None, Side.RIGHT, True),
        (Side.CENTRE, None, True),
        (Side.BOTH, Side.LEFT, True),
        (Side.RIGHT, Side.BOTH, True),
        (Side.BOTH, Side.CENTRE, False),
        (Side.CENTRE, Side.LEFT, False),
        (None, None, True),
    ],
)
def test_sides_compatible(a: Side | None, b: Side | None, expected: bool) -> None:
    assert sides_compatible(a, b) is expected
    assert sides_compatible(b, a) is expected


def test_canonical_zones_are_unique_and_include_core_panels() -> None:
    keys = [(z.part, z.side) for z in CANONICAL_ZONES]
    assert len(keys) == len(set(keys))
    assert (CarPart.ROOF, None) in keys
    assert (CarPart.FRONT_DOOR, Side.LEFT) in keys
    assert all(z.detail_es is None for z in CANONICAL_ZONES)


def test_every_canonical_zone_has_a_pin() -> None:
    assert all(diagram_point(z) is not None for z in CANONICAL_ZONES)


def test_diagram_points_in_unit_square_and_mirror_symmetric() -> None:
    assert DIAGRAM_POINTS
    for (part, side, detail), point in DIAGRAM_POINTS.items():
        assert 0.0 <= point.x <= 1.0
        assert 0.0 <= point.y <= 1.0
        if side is Side.RIGHT:
            left = DIAGRAM_POINTS[(part, Side.LEFT, detail)]
            assert left.x == pytest.approx(1.0 - point.x)
            assert left.y == point.y
            assert point.x > 0.5 > left.x


def test_diagram_axes_follow_the_contract() -> None:
    front = diagram_point(_z(CarPart.FRONT_BUMPER, Side.CENTRE))
    rear = diagram_point(_z(CarPart.REAR_BUMPER, Side.CENTRE))
    assert front is not None
    assert rear is not None
    assert front.y < 0.2 < 0.8 < rear.y


def test_diagram_point_both_uses_left_pin_and_none_side_is_honest() -> None:
    both = diagram_point(_z(CarPart.HEADLIGHT, Side.BOTH))
    left = diagram_point(_z(CarPart.HEADLIGHT, Side.LEFT))
    assert both is not None
    assert both == left
    assert both.x < 0.5
    assert diagram_point(_z(CarPart.FRONT_DOOR)) is None  # side-dependent part, no side: no invented pin
    assert diagram_point(_z(CarPart.ROOF)) is not None
    roof_left = diagram_point(_z(CarPart.ROOF, Side.LEFT))
    assert roof_left is not None
    assert roof_left.x == 0.5  # centre-line part ignores side


def test_diagram_point_detail_refines_then_falls_back() -> None:
    corner = diagram_point(_z(CarPart.FRONT_BUMPER, Side.RIGHT, "esquina"))
    plain = diagram_point(_z(CarPart.FRONT_BUMPER, Side.RIGHT))
    unknown_detail = diagram_point(_z(CarPart.FRONT_BUMPER, Side.RIGHT, "parte baja"))
    assert corner is not None
    assert plain is not None
    assert corner != plain
    assert unknown_detail == plain


def test_zone_label_es() -> None:
    assert (
        zone_label_es(_z(CarPart.REAR_BUMPER, Side.LEFT, "esquina"))
        == "paragolpes trasero, esquina izquierda"
    )
    assert zone_label_es(_z(CarPart.FRONT_DOOR, Side.RIGHT)) == "puerta delantera derecha"
    assert zone_label_es(_z(CarPart.MIRROR, Side.LEFT)) == "retrovisor izquierdo"
    assert zone_label_es(_z(CarPart.HEADLIGHT, Side.BOTH)) == "faro (ambos lados)"
    assert zone_label_es(_z(CarPart.ROOF, None, "entero")) == "techo, entero"


def test_parsed_zones_roundtrip_through_label() -> None:
    for zone in parse_zone_es("Puerta trasera derecha"):
        assert parse_zone_es(zone_label_es(zone)) == [zone]
