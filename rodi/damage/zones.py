"""Zone and damage vocabulary for L5: Spanish labels, parsing of RODI zone text, adjacency, diagram pins.

Pure functions and constants only (no I/O, no cv2). The vocabulary comes from RODI's "Zona" column as
described in ``.claude/rules/level-5-walkaround.md``; the parser is deliberately conservative: text it cannot
map to a known part yields no zone rather than a guess.
"""

from __future__ import annotations

import enum
import re
import unicodedata
from typing import Final

from rodi.contracts import CarPart, CarZone, DamageType, DiagramPoint, Side

# --------------------------------------------------------------------------------------------------------
# Spanish labels
# --------------------------------------------------------------------------------------------------------

# part -> (label without article, grammatical gender "m"/"f"; plural labels use "mp"/"fp")
_PART_LABELS: Final[dict[CarPart, tuple[str, str]]] = {
    CarPart.FRONT_BUMPER: ("paragolpes delantero", "m"),
    CarPart.REAR_BUMPER: ("paragolpes trasero", "m"),
    CarPart.BONNET: ("capó", "m"),
    CarPart.ROOF: ("techo", "m"),
    CarPart.ROOF_EDGE: ("borde del techo", "m"),
    CarPart.TAILGATE: ("portón trasero", "m"),
    CarPart.FRONT_WING: ("aleta delantera", "f"),
    CarPart.REAR_WING: ("aleta trasera", "f"),
    CarPart.FRONT_DOOR: ("puerta delantera", "f"),
    CarPart.REAR_DOOR: ("puerta trasera", "f"),
    CarPart.SILL: ("bajo de puerta", "m"),
    CarPart.PILLAR: ("pilar", "m"),
    CarPart.MIRROR: ("retrovisor", "m"),
    CarPart.HEADLIGHT: ("faro", "m"),
    CarPart.TAILLIGHT: ("piloto trasero", "m"),
    CarPart.GRILLE: ("calandra", "f"),
    CarPart.WINDSCREEN: ("parabrisas", "m"),
    CarPart.REAR_WINDOW: ("luneta", "f"),
    CarPart.SIDE_WINDOW: ("ventanilla", "f"),
    CarPart.FRONT_WHEEL: ("rueda delantera", "f"),
    CarPart.REAR_WHEEL: ("rueda trasera", "f"),
    CarPart.FUEL_FLAP: ("tapa de combustible", "f"),
    CarPart.OTHER: ("otra zona", "f"),
}
PART_LABEL_ES: Final[dict[CarPart, str]] = {part: label for part, (label, _) in _PART_LABELS.items()}

SIDE_LABEL_ES: Final[dict[Side, str]] = {
    Side.LEFT: "izquierda",
    Side.RIGHT: "derecha",
    Side.CENTRE: "centro",
    Side.BOTH: "ambos lados",
}

# Canonical sub-locations (CarZone.detail_es values this module emits; the engine's prompts use the same).
DETAIL_CORNER: Final = "esquina"
DETAIL_LOWER: Final = "parte baja"
DETAIL_WHEEL_ARCH: Final = "paso de rueda"
DETAIL_HANDLE: Final = "maneta"
DETAIL_BY_HEADLIGHT: Final = "junto al faro"
DETAIL_BY_TAILLIGHT: Final = "junto al piloto"
DETAIL_CENTRE: Final = "centro"
DETAIL_WHOLE: Final = "entero"
DETAILS_ES: Final[tuple[str, ...]] = (
    DETAIL_CORNER,
    DETAIL_LOWER,
    DETAIL_WHEEL_ARCH,
    DETAIL_HANDLE,
    DETAIL_BY_HEADLIGHT,
    DETAIL_BY_TAILLIGHT,
    DETAIL_CENTRE,
    DETAIL_WHOLE,
)

DAMAGE_LABEL_ES: Final[dict[DamageType, str]] = {
    DamageType.SCRATCH: "rayada",
    DamageType.SCUFF: "rozadura",
    DamageType.CHIP: "picotazo",
    DamageType.DENT: "abolladura",
    DamageType.IMPACT: "golpe",
    DamageType.CRACK: "grieta",
    DamageType.MISALIGNED_PART: "pieza desencajada",
    DamageType.PAINT_DAMAGE: "pintura dañada",
    DamageType.FADED: "pieza descolorida",
    DamageType.MISSING_PART: "pieza ausente",
    DamageType.BROKEN_GLASS: "cristal roto",
    DamageType.OTHER: "desperfecto",
}


class DamageFamily(enum.StrEnum):
    """Types that can be the same physical damage seen differently; used to cluster and to compare (plan s.3)."""

    SURFACE = "surface"  # scratch, scuff
    CHIP = "chip"
    DEFORMATION = "deformation"  # dent, impact, misaligned part, crack
    PAINT = "paint"  # paint damage, faded
    MISSING_PART = "missing_part"
    GLASS = "glass"
    OTHER = "other"


DAMAGE_FAMILY: Final[dict[DamageType, DamageFamily]] = {
    DamageType.SCRATCH: DamageFamily.SURFACE,
    DamageType.SCUFF: DamageFamily.SURFACE,
    DamageType.CHIP: DamageFamily.CHIP,
    DamageType.DENT: DamageFamily.DEFORMATION,
    DamageType.IMPACT: DamageFamily.DEFORMATION,
    DamageType.CRACK: DamageFamily.DEFORMATION,
    DamageType.MISALIGNED_PART: DamageFamily.DEFORMATION,
    DamageType.PAINT_DAMAGE: DamageFamily.PAINT,
    DamageType.FADED: DamageFamily.PAINT,
    DamageType.MISSING_PART: DamageFamily.MISSING_PART,
    DamageType.BROKEN_GLASS: DamageFamily.GLASS,
    DamageType.OTHER: DamageFamily.OTHER,
}


def damage_family(damage_type: DamageType) -> DamageFamily:
    return DAMAGE_FAMILY[damage_type]


def zone_label_es(zone: CarZone) -> str:
    """Lower-case Spanish name of a zone, e.g. "paragolpes trasero, esquina izquierda".

    No article and no capital: callers (description templates) add them.
    """
    label, gender = _PART_LABELS[zone.part]
    side = zone.side
    detail = zone.detail_es
    parts = [label]
    if side in (Side.LEFT, Side.RIGHT):
        if detail == DETAIL_CORNER:
            side_word = "izquierda" if side is Side.LEFT else "derecha"
            return f"{label}, {DETAIL_CORNER} {side_word}"
        if side is Side.LEFT:
            parts.append("izquierdo" if gender == "m" else "izquierda")
        else:
            parts.append("derecho" if gender == "m" else "derecha")
    elif side is Side.BOTH:
        parts.append("(ambos lados)")
    text = " ".join(parts)
    if detail and detail != DETAIL_CORNER:
        text = f"{text}, {detail}"
    return text


# --------------------------------------------------------------------------------------------------------
# Parsing RODI text
# --------------------------------------------------------------------------------------------------------


def _normalise(text: str) -> str:
    """Lower-case, accents stripped, whitespace collapsed (so "Portón" == "porton")."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped.lower()).strip()


_CLAUSE_CUT: Final = re.compile(r"\s(?:junto|cerca|al lado)\s")  # "junto al piloto": detail, not another part
_LEFT: Final = re.compile(r"\bizq\w*")  # izq., izquierda/o/as, izquierd...
_RIGHT: Final = re.compile(r"\b(?:dcha|drcha|der)\b|\bderech\w*|\bdrch\w*")
_BOTH: Final = re.compile(r"\bambos\b|\bambas\b|\b(?:los|las) (?:dos|2)\b")
_CENTRE: Final = re.compile(r"\bcentro\b|\bcentral\b|\bfrontal\b")
_FRONT_HINT: Final = re.compile(r"\bdelanter\w*|\bfrontal\b")
_REAR_HINT: Final = re.compile(r"\btraser\w*|\bposterior\w*")
_QUALIFIER_AFTER: Final = re.compile(r"\s+(delanter\w*|traser\w*|frontal|posterior\w*)")

# Order matters at equal start position (first alternative wins): "faro trasero" before "faro".
_PART_PATTERNS: Final[tuple[tuple[str, str], ...]] = (
    ("sill", r"bajo de (?:la )?puertas?|estribos?|taloneras?|umbrales?|faldones?"),
    ("roof_edge", r"borde (?:del|de el) techo"),
    ("roof", r"techos?"),
    ("tailgate", r"porton(?:es)?|maletero"),
    ("bumper", r"paragolpes|parachoques"),
    ("bonnet", r"capo"),
    ("wing", r"aletas?"),
    ("door", r"puertas?"),
    ("pillar", r"pilares|pilar|montantes?"),
    ("mirror", r"retrovisor\w*|espejos?"),
    ("taillight", r"pilotos?|faros? traser\w*"),
    ("headlight", r"faros?|opticas?"),
    ("grille", r"calandra|rejilla"),
    ("windscreen", r"parabrisas"),
    ("rear_window", r"luneta"),
    ("side_window", r"ventanill\w*"),
    ("wheel", r"llantas?|ruedas?|neumaticos?|tapacubos"),
    ("fuel", r"(?:boca|tapa|tapon)(?: de)? combustible|combustible"),
)
_PART_RE: Final = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in _PART_PATTERNS))

_FIXED_PARTS: Final[dict[str, CarPart]] = {
    "sill": CarPart.SILL,
    "roof_edge": CarPart.ROOF_EDGE,
    "roof": CarPart.ROOF,
    "tailgate": CarPart.TAILGATE,
    "bonnet": CarPart.BONNET,
    "pillar": CarPart.PILLAR,
    "mirror": CarPart.MIRROR,
    "taillight": CarPart.TAILLIGHT,
    "headlight": CarPart.HEADLIGHT,
    "grille": CarPart.GRILLE,
    "windscreen": CarPart.WINDSCREEN,
    "rear_window": CarPart.REAR_WINDOW,
    "side_window": CarPart.SIDE_WINDOW,
    "fuel": CarPart.FUEL_FLAP,
}
_FRONT_REAR_PARTS: Final[dict[str, tuple[CarPart, CarPart]]] = {
    "bumper": (CarPart.FRONT_BUMPER, CarPart.REAR_BUMPER),
    "wing": (CarPart.FRONT_WING, CarPart.REAR_WING),
    "door": (CarPart.FRONT_DOOR, CarPart.REAR_DOOR),
    "wheel": (CarPart.FRONT_WHEEL, CarPart.REAR_WHEEL),
}
# Parts that come as a pair; a plural noun without a side ("Faros", "Retrovisores") means both.
_PAIRED_PARTS: Final = frozenset({CarPart.HEADLIGHT, CarPart.TAILLIGHT, CarPart.MIRROR})

_DETAIL_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    (DETAIL_CORNER, re.compile(r"\besquina")),
    (DETAIL_LOWER, re.compile(r"\b(?:parte|zona) (?:baja|inferior)")),
    (DETAIL_WHEEL_ARCH, re.compile(r"paso de rueda")),
    (DETAIL_HANDLE, re.compile(r"\b(?:maneta|tirador)")),
    (DETAIL_BY_HEADLIGHT, re.compile(r"\bjunto (?:al|a el) faro")),
    (DETAIL_BY_TAILLIGHT, re.compile(r"\bjunto (?:al|a el) piloto")),
    (DETAIL_CENTRE, re.compile(r"\bcentro\b|\bcentral\b")),
    (DETAIL_WHOLE, re.compile(r"\bentero\b|\bentera\b|\bcompleto\b")),
)


def _first_detail(text: str) -> str | None:
    for detail, pattern in _DETAIL_PATTERNS:
        if pattern.search(text):
            return detail
    return None


def _side_of(text: str) -> Side | None:
    left = bool(_LEFT.search(text))
    right = bool(_RIGHT.search(text))
    if _BOTH.search(text) or (left and right):
        return Side.BOTH
    if left:
        return Side.LEFT
    if right:
        return Side.RIGHT
    if _CENTRE.search(text):
        return Side.CENTRE
    return None


def _orientations(qualifier: str | None, context: str) -> tuple[bool, bool]:
    """(front, rear) flags for a part that exists in a front and a rear variant."""
    if qualifier is not None:
        is_rear = qualifier.startswith(("traser", "posterior"))
        return (not is_rear, is_rear)
    return (bool(_FRONT_HINT.search(context)), bool(_REAR_HINT.search(context)))


def parse_zone_es(text: str) -> list[CarZone]:
    """Map a RODI "Zona" cell (Spanish free text) to zero or more contract zones.

    One cell can name several parts ("portón/paragolpes"), each gets the cell's side and detail. Side comes
    from izq./izquierd*/dcha./derech*/ambos/los dos/centro/frontal; detail from esquina/parte baja/paso de
    rueda/... . Text with no recognisable part (or a front/rear part with no way to tell which) gives [].
    Clauses after "junto/cerca" only contribute to the detail, never to part or side.
    """
    full = _normalise(text)
    if not full:
        return []
    cut = _CLAUSE_CUT.split(full, maxsplit=1)[0]
    matches = list(_PART_RE.finditer(cut))
    if not matches:
        return []

    blanked = cut
    parts: list[tuple[CarPart, bool]] = []  # (part, plural noun)
    for match in matches:
        name = str(match.lastgroup)
        plural = match.group(0).endswith("s")
        if name in _FIXED_PARTS:
            parts.append((_FIXED_PARTS[name], plural))
            continue
        pair = _FRONT_REAR_PARTS[name]
        qualifier_match = _QUALIFIER_AFTER.match(cut, match.end())
        qualifier = qualifier_match.group(1) if qualifier_match else None
        if qualifier_match:
            blanked = blanked.replace(qualifier_match.group(0), " ", 1)
        front, rear = _orientations(qualifier, cut)
        if front:
            parts.append((pair[0], plural))
        if rear:
            parts.append((pair[1], plural))

    side = _side_of(blanked)
    detail = _first_detail(full)
    zones: list[CarZone] = []
    for part, plural in parts:
        part_side = side
        if part_side is None and plural and part in _PAIRED_PARTS:
            part_side = Side.BOTH
        zone = CarZone(part=part, side=part_side, detail_es=detail)
        if zone not in zones:
            zones.append(zone)
    return zones


# Damage keywords on normalised text. Order = priority of listing only; a text can hit several families.
_DAMAGE_PATTERNS: Final[tuple[tuple[DamageFamily, re.Pattern[str]], ...]] = (
    (DamageFamily.CHIP, re.compile(r"picotazo|pequen\w+ impactos?|impactos? de piedra")),
    (DamageFamily.SURFACE, re.compile(r"rozadura|\brozad\w*|rayad\w*|rascad\w*|aranazo|raspon|\bmarcas?\b")),
    (
        DamageFamily.DEFORMATION,
        re.compile(
            r"abollad\w*|abolladura|\bgolpe|(?<!pequenos )(?<!pequenas )\bimpacto|hundid\w*|deformaci\w*"
            r"|pliegue|grieta|desencajad\w*"
        ),
    ),
    (
        DamageFamily.PAINT,
        re.compile(r"pintura|barniz|quemad\w*|desconchad\w*|levantad\w*|amarillent\w*|descolorid\w*|opacas?"),
    ),
    (DamageFamily.MISSING_PART, re.compile(r"\bfalta\w*|\bausente\b|\bsin tapa")),
    (DamageFamily.GLASS, re.compile(r"cristal (?:roto|rajado)|luna (?:rota|rajada)|parabrisas roto")),
)


def parse_damage_es(text: str) -> list[DamageFamily]:
    """Families named in a Spanish damage description, in vocabulary order, no duplicates; [] if none.

    Keyword based and meant for the ground-truth side (eval) and tests, not for model output.
    """
    norm = _normalise(text)
    return [family for family, pattern in _DAMAGE_PATTERNS if pattern.search(norm)]


# --------------------------------------------------------------------------------------------------------
# Canonical zones, neighbours, sides
# --------------------------------------------------------------------------------------------------------


def _zone(part: CarPart, side: Side | None = None) -> CarZone:
    return CarZone(part=part, side=side)


_LR: Final = (Side.LEFT, Side.RIGHT)
# Zones a full walk-around should cover: used to list "clean" (seen, no damage) and "unseen" zones.
CANONICAL_ZONES: Final[tuple[CarZone, ...]] = (
    *(_zone(CarPart.FRONT_BUMPER, side) for side in (Side.LEFT, Side.CENTRE, Side.RIGHT)),
    *(_zone(CarPart.REAR_BUMPER, side) for side in (Side.LEFT, Side.CENTRE, Side.RIGHT)),
    _zone(CarPart.BONNET),
    _zone(CarPart.ROOF),
    _zone(CarPart.TAILGATE),
    _zone(CarPart.WINDSCREEN),
    _zone(CarPart.REAR_WINDOW),
    *(
        _zone(part, side)
        for part in (
            CarPart.FRONT_WING,
            CarPart.REAR_WING,
            CarPart.FRONT_DOOR,
            CarPart.REAR_DOOR,
            CarPart.SILL,
            CarPart.MIRROR,
            CarPart.HEADLIGHT,
            CarPart.TAILLIGHT,
            CarPart.FRONT_WHEEL,
            CarPart.REAR_WHEEL,
        )
        for side in _LR
    ),
)

# Groups of parts that share a boundary: a detector may put a damage on either one (plan s.4 match rule).
_ADJACENT_GROUPS: Final[tuple[tuple[CarPart, ...], ...]] = (
    (CarPart.FRONT_BUMPER, CarPart.FRONT_WING, CarPart.HEADLIGHT),
    (CarPart.REAR_BUMPER, CarPart.REAR_WING, CarPart.TAILGATE, CarPart.TAILLIGHT),
    (CarPart.FRONT_DOOR, CarPart.REAR_DOOR, CarPart.SILL),
    (CarPart.FRONT_WING, CarPart.FRONT_DOOR),
    (CarPart.REAR_DOOR, CarPart.REAR_WING),
    (CarPart.ROOF, CarPart.ROOF_EDGE),
    (CarPart.REAR_WING, CarPart.FUEL_FLAP),
)


def _build_neighbours() -> dict[CarPart, frozenset[CarPart]]:
    table: dict[CarPart, set[CarPart]] = {part: set() for part in CarPart}
    for group in _ADJACENT_GROUPS:
        for part in group:
            table[part].update(other for other in group if other is not part)
    return {part: frozenset(others) for part, others in table.items()}


PART_NEIGHBOURS: Final[dict[CarPart, frozenset[CarPart]]] = _build_neighbours()


def parts_compatible(a: CarPart, b: CarPart) -> bool:
    """Same part, or parts sharing a boundary (symmetric)."""
    return a is b or b in PART_NEIGHBOURS[a]


def sides_compatible(a: Side | None, b: Side | None) -> bool:
    """Equal, or one unknown, or BOTH against left/right. BOTH vs CENTRE is not compatible."""
    if a is None or b is None or a is b:
        return True
    return Side.BOTH in (a, b) and Side.CENTRE not in (a, b)


# --------------------------------------------------------------------------------------------------------
# Top-down diagram pins
# --------------------------------------------------------------------------------------------------------

# Pin positions on the top-down diagram: x 0 = car's left .. 1 = right, y 0 = front .. 1 = rear
# (DiagramPoint contract). Hand-placed for a generic saloon outline; only RIGHT and CENTRE are authored,
# LEFT is the mirror image (x -> 1 - x) so the diagram is symmetric by construction.
_Key = tuple[CarPart, Side, str | None]
_AUTHORED: Final[dict[_Key, tuple[float, float]]] = {
    (CarPart.FRONT_BUMPER, Side.CENTRE, None): (0.50, 0.03),
    (CarPart.FRONT_BUMPER, Side.RIGHT, None): (0.70, 0.04),
    (CarPart.FRONT_BUMPER, Side.RIGHT, DETAIL_CORNER): (0.80, 0.06),
    (CarPart.REAR_BUMPER, Side.CENTRE, None): (0.50, 0.97),
    (CarPart.REAR_BUMPER, Side.RIGHT, None): (0.70, 0.96),
    (CarPart.REAR_BUMPER, Side.RIGHT, DETAIL_CORNER): (0.80, 0.94),
    (CarPart.BONNET, Side.CENTRE, None): (0.50, 0.15),
    (CarPart.ROOF, Side.CENTRE, None): (0.50, 0.50),
    (CarPart.ROOF_EDGE, Side.CENTRE, None): (0.50, 0.50),
    (CarPart.ROOF_EDGE, Side.RIGHT, None): (0.78, 0.50),
    (CarPart.TAILGATE, Side.CENTRE, None): (0.50, 0.92),
    (CarPart.FRONT_WING, Side.RIGHT, None): (0.88, 0.20),
    (CarPart.REAR_WING, Side.RIGHT, None): (0.88, 0.80),
    (CarPart.FRONT_DOOR, Side.RIGHT, None): (0.92, 0.38),
    (CarPart.REAR_DOOR, Side.RIGHT, None): (0.92, 0.60),
    (CarPart.SILL, Side.RIGHT, None): (0.94, 0.50),
    (CarPart.PILLAR, Side.RIGHT, None): (0.86, 0.45),
    (CarPart.MIRROR, Side.RIGHT, None): (0.95, 0.30),
    (CarPart.HEADLIGHT, Side.RIGHT, None): (0.72, 0.06),
    (CarPart.TAILLIGHT, Side.RIGHT, None): (0.72, 0.95),
    (CarPart.GRILLE, Side.CENTRE, None): (0.50, 0.04),
    (CarPart.WINDSCREEN, Side.CENTRE, None): (0.50, 0.30),
    (CarPart.REAR_WINDOW, Side.CENTRE, None): (0.50, 0.78),
    (CarPart.SIDE_WINDOW, Side.RIGHT, None): (0.88, 0.50),
    (CarPart.FRONT_WHEEL, Side.RIGHT, None): (0.94, 0.20),
    (CarPart.REAR_WHEEL, Side.RIGHT, None): (0.94, 0.78),
    (CarPart.FUEL_FLAP, Side.RIGHT, None): (0.90, 0.82),
    (CarPart.OTHER, Side.CENTRE, None): (0.50, 0.50),
}


def _build_diagram_points() -> dict[_Key, DiagramPoint]:
    points: dict[_Key, DiagramPoint] = {}
    for (part, side, detail), (x, y) in _AUTHORED.items():
        points[(part, side, detail)] = DiagramPoint(x=x, y=y)
        if side is Side.RIGHT:
            points[(part, Side.LEFT, detail)] = DiagramPoint(x=round(1.0 - x, 6), y=y)
    return points


# (part, side, detail) -> pin, with left entries mirrored from right. BOTH is not stored: it uses the left pin.
DIAGRAM_POINTS: Final[dict[_Key, DiagramPoint]] = _build_diagram_points()


def diagram_point(zone: CarZone) -> DiagramPoint | None:
    """Pin for a zone, or None when it cannot be placed honestly (side-dependent part with no side).

    Falls back from (part, side, detail) to (part, side), then to the part's centre-line pin when the part
    has no per-side pin (roof, bonnet...). ``Side.BOTH`` returns the LEFT pin; the UI draws the mirrored one.
    """
    side = zone.side
    if side is Side.BOTH:
        side = Side.LEFT
    candidates: list[_Key] = []
    if side is not None:
        candidates += [(zone.part, side, zone.detail_es), (zone.part, side, None)]
    if side in (None, Side.CENTRE, Side.LEFT, Side.RIGHT):
        candidates += [(zone.part, Side.CENTRE, zone.detail_es), (zone.part, Side.CENTRE, None)]
    for key in candidates:
        point = DIAGRAM_POINTS.get(key)
        if point is not None:
            return point
    return None
