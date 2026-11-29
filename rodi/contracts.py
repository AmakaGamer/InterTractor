"""Single interface between all Rodi Vision modules (D-004, schema v1.0 per D-009).

Every value that crosses a module boundary (CLI, API, report, app) is one of these Pydantic models.
Rules baked in here so every producer and consumer agrees:

* Every measurement carries ``status``, ``confidence``, ``needs_verification``, ``flags``, ``origin`` and
  ``meta`` (the :class:`Assessment` base). ``unmeasurable``/``error`` need a human-readable ``reason``.
* Unknown values are ``None`` (JSON ``null``), never guessed.
* Depths are stored at 0.1 mm resolution; traffic-light thresholds live only here (:func:`tread_category`).
* Derived fields (``min_mm``, ``category``...) are computed here; a producer that sends a different value
  gets a validation error instead of a silent repair.
* Compatibility: new fields are optional additions; enum values may be added (clients must tolerate unknown
  values); renaming/removing anything bumps :data:`SCHEMA_VERSION` with a new DECISIONS entry.

The functions each owner implements are described by the ``Protocol`` classes at the bottom; the registry in
``rodi/services.py`` falls back to ``rodi/mocks.py`` until a real implementation exists.
"""

from __future__ import annotations

import enum
import math
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, ClassVar, Literal, Protocol, Self, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.0"
M = TypeVar("M", bound=BaseModel)

# --------------------------------------------------------------------------------------------- primitives

Confidence = Annotated[float, Field(ge=0.0, le=1.0, description="0 = no evidence, 1 = certain.")]
ElementId = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$",
        description="Stable, filename-safe id of one graded element (tyre, image, code, video).",
    ),
]
Unit01 = Annotated[float, Field(ge=0.0, le=1.0)]


def _no_parent_segments(ref: str) -> str:
    if ".." in ref.split("/"):
        raise ValueError("artefact refs must not contain '..'")
    return ref


ArtifactRef = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$",
        description="Relative artefact path/id (no '..', no leading '/'); the API resolves it under its root.",
    ),
    AfterValidator(_no_parent_segments),
]


class _Model(BaseModel):
    """Base for every contract model: typos in field names are errors, not silently dropped."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Status(enum.StrEnum):
    OK = "ok"
    LOW_CONFIDENCE = "low_confidence"  # value present but should be checked by a human
    UNMEASURABLE = "unmeasurable"  # input usable as a file, but no trustworthy value -> manual entry
    ERROR = "error"  # processing failed (bug, decode failure, service down)


class Origin(enum.StrEnum):
    AUTO = "auto"  # produced by our pipeline
    MANUAL = "manual"  # typed/corrected by the receptionist
    MOCK = "mock"  # placeholder data from rodi/mocks.py; must never reach a customer report


class FlagCode(enum.StrEnum):
    # image / video quality
    BLURRY = "blurry"
    UNDEREXPOSED = "underexposed"
    OVEREXPOSED = "overexposed"
    GLARE = "glare"
    LOW_RESOLUTION = "low_resolution"
    OBJECT_NOT_FOUND = "object_not_found"
    PARTIAL_VIEW = "partial_view"
    OCCLUDED = "occluded"
    DIRTY = "dirty"
    WET = "wet"
    REFERENCE_NOT_FOUND = "reference_not_found"  # coin/ruler/template missing in an L3 photo
    # reading / parsing
    OCR_CORRECTION = "ocr_correction"  # e.g. O->0; ``message`` says which
    PARSE_AMBIGUOUS = "parse_ambiguous"
    FIELD_MISSING = "field_missing"  # ``field`` names it
    DOT_AMBIGUOUS = "dot_ambiguous"  # e.g. pre-2000 3-digit DOT
    READS_DISAGREE = "reads_disagree"
    # measurement
    OUT_OF_RANGE = "out_of_range"
    VALUE_CLAMPED = "value_clamped"
    NEAR_THRESHOLD = "near_threshold"
    METHODS_DISAGREE = "methods_disagree"
    UNEVEN_WEAR = "uneven_wear"
    TYRE_OLD = "tyre_old"  # advice, not a legal rule
    # pipeline
    LLM_FAILED = "llm_failed"
    LLM_REFUSED = "llm_refused"
    FALLBACK_USED = "fallback_used"
    MOCK_DATA = "mock_data"
    OTHER = "other"


class Flag(_Model):
    """One reason for doubt. ``field`` points at the affected field (e.g. ``"dot.year"``)."""

    code: FlagCode
    message: str | None = None
    field: str | None = None


class Meta(_Model):
    """Traceability. The only place where wall-clock timestamps may appear (keeps outputs diffable)."""

    method: str = Field(
        description='Which path produced the value, e.g. "l1_parser", "vlm_sidewall", "mock".'
    )
    model: str | None = Field(default=None, description="Model id when an AI model was used.")
    prompt_version: str | None = None
    input_sha256: list[str] = Field(default_factory=list)
    elapsed_s: float | None = Field(default=None, ge=0.0)
    created_at: datetime | None = None
    extra: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class Assessment(_Model):
    """Common uncertainty envelope of every measurement result (see robustness-uncertainty rule)."""

    schema_version: str = SCHEMA_VERSION
    status: Status
    confidence: Confidence
    needs_verification: bool = False
    flags: list[Flag] = Field(default_factory=list)
    reason: str | None = Field(default=None, description="Human-readable why; required if not ok.")
    origin: Origin = Origin.AUTO
    meta: Meta

    @model_validator(mode="after")
    def _check_envelope(self) -> Self:
        if self.status in (Status.UNMEASURABLE, Status.ERROR) and not self.reason:
            raise ValueError(f"status={self.status} requires a reason")
        if self.status is Status.LOW_CONFIDENCE and not self.needs_verification:
            raise ValueError("status=low_confidence implies needs_verification=True")
        return self


def _failure_kwargs(status: Status, reason: str, method: str, flags: Sequence[Flag]) -> dict[str, object]:
    if status not in (Status.UNMEASURABLE, Status.ERROR):
        raise ValueError("failed() is only for unmeasurable/error results")
    return {
        "status": status,
        "confidence": 0.0,
        "needs_verification": True,
        "flags": list(flags),
        "reason": reason,
        "meta": Meta(method=method),
    }


# ------------------------------------------------------------------------------- vehicle / positions


class TyrePosition(enum.StrEnum):
    FL = "FL"  # front left (driver's view, facing forward)
    FR = "FR"
    RL = "RL"
    RR = "RR"
    SPARE = "SPARE"


class Axle(enum.StrEnum):
    FRONT = "front"
    REAR = "rear"


AXLE_OF: dict[TyrePosition, Axle | None] = {
    TyrePosition.FL: Axle.FRONT,
    TyrePosition.FR: Axle.FRONT,
    TyrePosition.RL: Axle.REAR,
    TyrePosition.RR: Axle.REAR,
    TyrePosition.SPARE: None,
}


class InspectionKind(enum.StrEnum):
    CHECK_IN = "check_in"
    CHECK_OUT = "check_out"


# ------------------------------------------------------------------------------------ L1 / L2 sidewall


class Construction(enum.StrEnum):
    RADIAL = "R"
    DIAGONAL = "D"
    BIAS_BELTED = "B"


class VehicleClass(enum.StrEnum):
    PASSENGER = "P"  # "P205/55R16" or no prefix (metric/ETRTO)
    LIGHT_TRUCK = "LT"
    COMMERCIAL = "C"  # suffix, e.g. "215/65 R16C"
    TEMPORARY = "T"  # space-saver spare


class TyreMarking(enum.StrEnum):
    """Extra sidewall markings (values = how they are printed). Extend additively."""

    XL = "XL"
    RF = "RF"  # reinforced (same meaning as XL); NOT run-flat
    RUN_FLAT = "RUNFLAT"  # RFT/ROF/SSR/ZP/DSST... normalised
    M_S = "M+S"
    THREE_PMSF = "3PMSF"
    TUBELESS = "TUBELESS"
    TUBE_TYPE = "TT"
    RADIAL = "RADIAL"
    REINFORCED_SIDEWALL = "REINFORCED"
    FR = "FR"  # rim protector
    ELECTRIC = "EV"


class DotCode(_Model):
    """DOT/TIN. Only week+year are needed for age; the rest is informative."""

    raw: str
    plant_code: str | None = None
    size_code: str | None = None
    options_code: str | None = None
    week: int | None = Field(default=None, ge=1, le=53)
    year: int | None = Field(default=None, ge=2000, le=2099, description="None for pre-2000 3-digit codes.")
    reference_date: date | None = Field(default=None, description="Date used to compute age_years.")
    age_years: float | None = Field(default=None, ge=0.0)


class TyreSpec(_Model):
    """Decoded sidewall size/service description, e.g. ``205/55 R16 91V`` + DOT."""

    raw: str = Field(description="Input as received (L1 text) or as transcribed (L2).")
    normalized: str | None = Field(default=None, description='Canonical form, e.g. "205/55 R16 91V".')
    vehicle_class: VehicleClass | None = None
    width_mm: int | None = Field(default=None, ge=95, le=455)
    aspect_ratio: int | None = Field(default=None, ge=20, le=110)
    construction: Construction | None = None
    zr: bool = Field(default=False, description='"ZR" in the size: speed above 240 km/h.')
    rim_in: float | None = Field(default=None, ge=8, le=30)
    load_index: int | None = Field(default=None, ge=0, le=279)
    load_index_dual: int | None = Field(default=None, ge=0, le=279, description='Second index of "104/102R".')
    load_kg: int | None = Field(default=None, gt=0)
    load_kg_dual: int | None = Field(default=None, gt=0)
    speed_symbol: str | None = Field(default=None, pattern=r"^([A-Z]|A[1-8])$")
    speed_kmh: int | None = Field(default=None, gt=0, le=500)
    speed_is_minimum: bool = Field(default=False, description='True for "ZR"/"(Y)": speed_kmh is a floor.')
    markings: list[TyreMarking] = Field(default_factory=list)
    dot: DotCode | None = None


class TyreCodeResult(Assessment):
    """Output of L1 (text -> spec) and L2 (sidewall photo(s) -> spec). One per element."""

    level: Literal[1, 2]
    element_id: ElementId
    position: TyrePosition | None = None
    spec: TyreSpec | None = None
    transcription: str | None = Field(default=None, description="L1: input text. L2: verbatim reading.")
    field_confidence: dict[str, Confidence] = Field(
        default_factory=dict, description='Per-field confidence keyed by TyreSpec path, e.g. "dot.year".'
    )
    source_files: list[str] = Field(default_factory=list, description="Basenames only, never full paths.")

    @model_validator(mode="after")
    def _spec_when_ok(self) -> Self:
        if self.status in (Status.OK, Status.LOW_CONFIDENCE) and self.spec is None:
            raise ValueError("ok/low_confidence results need a spec")
        return self

    @classmethod
    def failed(
        cls,
        *,
        level: Literal[1, 2],
        element_id: str,
        status: Status,
        reason: str,
        method: str,
        flags: Sequence[Flag] = (),
    ) -> Self:
        return cls(level=level, element_id=element_id, **_failure_kwargs(status, reason, method, flags))


# --------------------------------------------------------------------------------------- L3 tread depth

# Traffic light from the RODI slides (slide 8). Single source of truth for B (L3), C (L4) and the CLI.
LEGAL_MIN_MM = 1.6  # < 1.6 mm: illegal (EU legal minimum)
CHANGE_BELOW_MM = 3.0  # 1.6-3 mm: change
PLAN_BELOW_MM = 4.0  # 3-4 mm: plan; >= 4 mm: ok
TREAD_THRESHOLDS_MM = (LEGAL_MIN_MM, CHANGE_BELOW_MM, PLAN_BELOW_MM)
MAX_PLAUSIBLE_DEPTH_MM = 20.0  # sanity bound (new car tyres ~8 mm, some 4x4/winter ~12 mm)
UNEVEN_WEAR_MM = 1.0  # heuristic (guess, tune with data): zone gap that counts as uneven wear
DEPTH_RESOLUTION_DECIMALS = 1  # contract resolution: 0.1 mm


class TreadZone(enum.StrEnum):
    """Across the tread width. inner = towards the car's centre when mounted (definition in capture protocol)."""

    INNER = "inner"
    CENTRE = "centre"
    OUTER = "outer"


ZONE_ORDER: tuple[TreadZone, ...] = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)


class TreadCategory(enum.StrEnum):
    ILLEGAL = "illegal"  # Il·legal (red)
    CHANGE = "change"  # Canviar (orange)
    PLAN = "plan"  # Planificar (yellow)
    OK = "ok"  # Correcte (green)


class WearPattern(enum.StrEnum):
    EVEN = "even"
    INNER_EDGE = "inner_edge"  # typical of misalignment (camber/toe)
    OUTER_EDGE = "outer_edge"
    BOTH_EDGES = "both_edges"  # typical of under-inflation
    CENTRE = "centre"  # typical of over-inflation
    UNKNOWN = "unknown"  # fewer than 3 zones measured


def tread_category(depth_mm: float) -> TreadCategory:
    """Traffic-light category for a depth in mm (thresholds from the RODI slides)."""
    if depth_mm < LEGAL_MIN_MM:
        return TreadCategory.ILLEGAL
    if depth_mm < CHANGE_BELOW_MM:
        return TreadCategory.CHANGE
    if depth_mm < PLAN_BELOW_MM:
        return TreadCategory.PLAN
    return TreadCategory.OK


def interval_crosses_threshold(depth_mm: float, uncertainty_mm: float) -> bool:
    """True if [depth - u, depth + u] straddles a traffic-light threshold -> set needs_verification."""
    low, high = depth_mm - uncertainty_mm, depth_mm + uncertainty_mm
    return any(low < t <= high for t in TREAD_THRESHOLDS_MM)


def wear_pattern(depths: dict[TreadZone, float]) -> WearPattern:
    """Classify wear from the three zone depths (mm); heuristic threshold UNEVEN_WEAR_MM."""
    if set(depths) != set(ZONE_ORDER):
        return WearPattern.UNKNOWN
    inner, centre, outer = (depths[z] for z in ZONE_ORDER)
    gap = UNEVEN_WEAR_MM
    if centre <= inner - gap and centre <= outer - gap:
        return WearPattern.CENTRE
    if inner <= centre - gap and outer <= centre - gap:
        return WearPattern.BOTH_EDGES
    if inner <= min(centre, outer) - gap:
        return WearPattern.INNER_EDGE
    if outer <= min(centre, inner) - gap:
        return WearPattern.OUTER_EDGE
    return WearPattern.EVEN


def _round_mm(value: float | None) -> float | None:
    return None if value is None else round(value, DEPTH_RESOLUTION_DECIMALS)


def _ceil_mm(value: float | None) -> float | None:
    """Round an uncertainty UP to the contract resolution (conservative: never shrinks the interval)."""
    if value is None:
        return None
    scale = float(10**DEPTH_RESOLUTION_DECIMALS)
    return math.ceil(round(value * scale, 6)) / scale


def clamp_depth(depth_mm: float) -> tuple[float, Flag | None]:
    """Clamp a raw estimate into [0, MAX_PLAUSIBLE_DEPTH_MM]; returns the flag to attach if it was clamped."""
    clamped = min(max(depth_mm, 0.0), MAX_PLAUSIBLE_DEPTH_MM)
    if clamped == depth_mm:
        return depth_mm, None
    return clamped, Flag(
        code=FlagCode.VALUE_CLAMPED, message=f"raw estimate {depth_mm:.2f} mm", field="depth_mm"
    )


class ZoneDepth(_Model):
    """One zone. Measured zones need an uncertainty (> 0); it is rounded UP to 0.1 mm."""

    zone: TreadZone
    depth_mm: float | None = Field(default=None, ge=0.0, le=MAX_PLAUSIBLE_DEPTH_MM)
    uncertainty_mm: float | None = Field(
        default=None, gt=0.0, description="Half-width of the ~90% interval around depth_mm."
    )
    confidence: Confidence
    status: Status
    flags: list[Flag] = Field(default_factory=list)
    category: TreadCategory | None = Field(default=None, description="Derived from depth_mm.")

    @field_validator("depth_mm")
    @classmethod
    def _resolution(cls, value: float | None) -> float | None:
        return _round_mm(value)

    @field_validator("uncertainty_mm")
    @classmethod
    def _resolution_up(cls, value: float | None) -> float | None:
        return _ceil_mm(value)

    @property
    def measured(self) -> bool:
        return self.status in (Status.OK, Status.LOW_CONFIDENCE)

    @property
    def near_threshold(self) -> bool:
        """Uncertainty interval straddles a traffic-light threshold (also covers rounding across one)."""
        if self.depth_mm is None or self.uncertainty_mm is None:
            return False
        return interval_crosses_threshold(self.depth_mm, self.uncertainty_mm)

    @model_validator(mode="after")
    def _derive(self) -> Self:
        if self.measured and (self.depth_mm is None or self.uncertainty_mm is None):
            raise ValueError(f"zone {self.zone}: status={self.status} needs depth_mm and uncertainty_mm")
        if not self.measured and self.depth_mm is not None:
            raise ValueError(f"zone {self.zone}: status={self.status} must not carry a depth")
        expected = None if self.depth_mm is None else tread_category(self.depth_mm)
        if self.category is not None and self.category != expected:
            raise ValueError(f"zone {self.zone}: category {self.category} inconsistent with depth")
        self.category = expected
        return self


class TreadResult(Assessment):
    """Output of L3: one per tyre, three zones (0.1 mm).

    Invariants: ``ok`` means all three zones are ``ok``; ``needs_verification`` must be true when any zone is
    low-confidence/unmeasured or near a threshold; ``category`` only when all three zones are measured.
    """

    DERIVED_FIELDS: ClassVar[frozenset[str]] = frozenset({"min_mm", "mean_mm", "category", "wear"})

    level: Literal[3] = 3
    element_id: ElementId
    position: TyrePosition | None = None
    zones: list[ZoneDepth] = Field(default_factory=list)
    min_mm: float | None = Field(default=None, description="Derived: min of measured zones.")
    mean_mm: float | None = Field(default=None, description="Derived: mean of measured zones.")
    category: TreadCategory | None = Field(
        default=None, description="Derived from min_mm; None unless all three zones are measured."
    )
    wear: WearPattern = Field(default=WearPattern.UNKNOWN, description="Derived from the zone depths.")
    source_files: list[str] = Field(default_factory=list, description="Basenames only.")

    @model_validator(mode="after")
    def _derive(self) -> Self:
        seen = [z.zone for z in self.zones]
        if len(seen) != len(set(seen)):
            raise ValueError("each tread zone may appear only once")
        if self.status in (Status.OK, Status.LOW_CONFIDENCE) and set(seen) != set(ZONE_ORDER):
            raise ValueError("ok/low_confidence tread results need inner, centre and outer zones")
        if self.status is Status.OK and any(z.status is not Status.OK for z in self.zones):
            raise ValueError("status=ok requires every zone ok; use low_confidence")
        doubtful = any(
            not z.measured or z.status is Status.LOW_CONFIDENCE or z.near_threshold for z in self.zones
        )
        if doubtful and not self.needs_verification:
            raise ValueError(
                "a zone is unmeasured, low-confidence or near a threshold: set needs_verification"
            )
        self.zones.sort(key=lambda z: ZONE_ORDER.index(z.zone))
        self._set_derived(self._expected_derived())
        return self

    def _expected_derived(self) -> dict[str, object]:
        depths = {z.zone: z.depth_mm for z in self.zones if z.depth_mm is not None}
        values = list(depths.values())
        complete = set(depths) == set(ZONE_ORDER)
        return {
            "min_mm": _round_mm(min(values)) if values else None,
            "mean_mm": _round_mm(sum(values) / len(values)) if values else None,
            "category": tread_category(min(values)) if complete else None,
            "wear": wear_pattern(depths),
        }

    def _set_derived(self, derived: dict[str, object]) -> None:
        for name, expected in derived.items():
            given = getattr(self, name)
            if name in self.model_fields_set and given != expected:
                raise ValueError(f"{name}={given!r} inconsistent with zones (expected {expected!r})")
            setattr(self, name, expected)

    @classmethod
    def failed(
        cls,
        *,
        element_id: str,
        status: Status,
        reason: str,
        method: str,
        flags: Sequence[Flag] = (),
        position: TyrePosition | None = None,
    ) -> Self:
        return cls(element_id=element_id, position=position, **_failure_kwargs(status, reason, method, flags))


# ------------------------------------------------------------------------------- L5 walk-around damage


class CarPart(enum.StrEnum):
    """Body parts matching RODI's "Zona" vocabulary (Spanish labels live in rodi/damage/zones.py)."""

    FRONT_BUMPER = "front_bumper"  # Paragolpes delantero
    REAR_BUMPER = "rear_bumper"  # Paragolpes trasero
    BONNET = "bonnet"  # Capó
    ROOF = "roof"  # Techo
    ROOF_EDGE = "roof_edge"  # Borde del techo
    TAILGATE = "tailgate"  # Portón trasero / maletero
    FRONT_WING = "front_wing"  # Aleta delantera
    REAR_WING = "rear_wing"  # Aleta trasera
    FRONT_DOOR = "front_door"  # Puerta delantera
    REAR_DOOR = "rear_door"  # Puerta trasera
    SILL = "sill"  # Bajo de puerta / estribo / talonera
    PILLAR = "pillar"  # Pilar
    MIRROR = "mirror"  # Retrovisor
    HEADLIGHT = "headlight"  # Faro
    TAILLIGHT = "taillight"  # Piloto trasero
    GRILLE = "grille"  # Calandra / rejilla
    WINDSCREEN = "windscreen"  # Parabrisas
    REAR_WINDOW = "rear_window"  # Luneta
    SIDE_WINDOW = "side_window"  # Ventanilla
    FRONT_WHEEL = "front_wheel"  # Llanta/rueda delantera (rim, tyre, hubcap)
    REAR_WHEEL = "rear_wheel"
    FUEL_FLAP = "fuel_flap"  # Boca/tapa de combustible
    OTHER = "other"


class Side(enum.StrEnum):
    """Vehicle frame (driver's view, facing forward)."""

    LEFT = "left"
    RIGHT = "right"
    CENTRE = "centre"
    BOTH = "both"  # "Ambos faros", "Retrovisores (los dos)"


class DamageType(enum.StrEnum):
    SCRATCH = "scratch"  # rayada / rascada
    SCUFF = "scuff"  # rozadura
    CHIP = "chip"  # picotazo
    DENT = "dent"  # abolladura
    IMPACT = "impact"  # golpe
    CRACK = "crack"  # grieta
    MISALIGNED_PART = "misaligned_part"  # pieza desencajada
    PAINT_DAMAGE = "paint_damage"  # pintura quemada / desconchada
    FADED = "faded"  # ópticas amarillentas, carcasas descoloridas
    MISSING_PART = "missing_part"  # tapacubos, tapa de combustible
    BROKEN_GLASS = "broken_glass"
    OTHER = "other"


class Severity(enum.StrEnum):
    MINOR = "minor"
    MODERATE = "moderate"
    SEVERE = "severe"
    UNKNOWN = "unknown"


class DamageStatus(enum.StrEnum):
    """RODI's "Estado" column (D-006)."""

    CONFIRMED = "confirmed"  # Confirmado
    PENDING_VERIFICATION = "pending_verification"  # Pendiente de verificar


class ReviewDecision(enum.StrEnum):
    """Receptionist's one-tap review in the app (D-006)."""

    UNREVIEWED = "unreviewed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class CarZone(_Model):
    part: CarPart
    side: Side | None = None
    detail_es: str | None = Field(
        default=None, description='Free sub-location, e.g. "esquina", "parte baja".'
    )


class TimeRange(_Model):
    start_s: float = Field(ge=0.0)
    end_s: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end_s < self.start_s:
            raise ValueError("end_s must be >= start_s")
        return self


class BBox(_Model):
    """Normalised to the frame: (0,0) top-left, w/h fractions of width/height."""

    x: Unit01
    y: Unit01
    w: Annotated[float, Field(gt=0.0, le=1.0)]
    h: Annotated[float, Field(gt=0.0, le=1.0)]

    @model_validator(mode="after")
    def _inside(self) -> Self:
        eps = 1e-6
        if self.x + self.w > 1.0 + eps or self.y + self.h > 1.0 + eps:
            raise ValueError("bbox must lie inside the frame")
        return self


class Evidence(_Model):
    """A frame that shows the damage. ``*_ref`` are artefact ids/relative paths the API can serve."""

    timestamp_s: float = Field(ge=0.0)
    frame_ref: ArtifactRef
    bbox: BBox | None = None
    crop_ref: ArtifactRef | None = None
    sharpness: float | None = Field(default=None, ge=0.0, description="Laplacian variance of the frame.")


class DiagramPoint(_Model):
    """Pin on the top-down car diagram: x 0 = car's left, 1 = right; y 0 = front, 1 = rear."""

    x: Unit01
    y: Unit01


class DamageItem(_Model):
    damage_id: str = Field(description="Stable id within the inspection, e.g. 'd01'; survives renumbering.")
    number: int = Field(ge=1, description="Pin number shown on the diagram, list and PDF.")
    zone: CarZone
    damage_type: DamageType
    description_es: str = Field(description="Short customer-readable description (Spanish).")
    severity: Severity = Severity.UNKNOWN
    confidence: Confidence
    status: DamageStatus
    seen: list[TimeRange] = Field(default_factory=list, description="Where it is visible in the video.")
    seen_whole_video: bool = False  # RODI's "Todo el vídeo"
    evidence: list[Evidence] = Field(default_factory=list, description="Best frame first.")
    diagram: DiagramPoint | None = None
    flags: list[Flag] = Field(default_factory=list)
    origin: Origin = Origin.AUTO
    review: ReviewDecision = ReviewDecision.UNREVIEWED
    review_note: str | None = None


class VideoInfo(_Model):
    filename: str = Field(description="Basename only.")
    duration_s: float = Field(ge=0.0)
    fps: float = Field(gt=0.0)
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)
    frames_analysed: int = Field(default=0, ge=0)


class WalkaroundResult(Assessment):
    """Output of L5: one per 360° video."""

    level: Literal[5] = 5
    element_id: ElementId
    kind: InspectionKind = InspectionKind.CHECK_IN
    video: VideoInfo | None = None
    damages: list[DamageItem] = Field(default_factory=list)
    clean_zones: list[CarZone] = Field(default_factory=list, description='"Sin daños apreciables en: ..."')
    unseen_zones: list[CarZone] = Field(default_factory=list, description="Not visible enough to judge.")
    hero_frame: Evidence | None = None

    @model_validator(mode="after")
    def _unique(self) -> Self:
        numbers = [d.number for d in self.damages]
        ids = [d.damage_id for d in self.damages]
        if len(numbers) != len(set(numbers)) or len(ids) != len(set(ids)):
            raise ValueError("damage numbers and damage_ids must be unique")
        return self

    @classmethod
    def failed(
        cls,
        *,
        element_id: str,
        status: Status,
        reason: str,
        method: str,
        flags: Sequence[Flag] = (),
        kind: InspectionKind = InspectionKind.CHECK_IN,
    ) -> Self:
        return cls(element_id=element_id, kind=kind, **_failure_kwargs(status, reason, method, flags))


class DamageMatch(_Model):
    check_in_id: str
    check_out_id: str
    confidence: Confidence


class WalkaroundDiff(_Model):
    """Stretch (L5 extra): check-in vs check-out."""

    schema_version: str = SCHEMA_VERSION
    check_in_element_id: ElementId
    check_out_element_id: ElementId
    matched: list[DamageMatch] = Field(default_factory=list)
    new_damage_ids: list[str] = Field(default_factory=list, description="Check-out ids not seen at check-in.")
    not_seen_damage_ids: list[str] = Field(
        default_factory=list, description="Check-in ids missing at check-out."
    )
    meta: Meta


# ------------------------------------------------------------------------------ inspection / L4 report


class Vehicle(_Model):
    """Plate is personal data: never log it, never send it to an AI service."""

    plate: str | None = None
    make_model: str | None = None
    colour: str | None = None
    mileage_km: int | None = Field(default=None, ge=0)
    order_number: str | None = None


class TyreInspection(_Model):
    position: TyrePosition
    sidewall: TyreCodeResult | None = None
    tread: TreadResult | None = None

    @model_validator(mode="after")
    def _same_position(self) -> Self:
        for part in (self.sidewall, self.tread):
            if part is not None and part.position not in (None, self.position):
                raise ValueError(f"{type(part).__name__}.position={part.position} != {self.position}")
        return self


class AxleAction(enum.StrEnum):
    NONE = "none"
    PLAN = "plan"  # plan replacement soon
    REPLACE = "replace"
    REPLACE_NOW = "replace_now"  # illegal tread


class AxleRecommendation(_Model):
    axle: Axle
    action: AxleAction
    reason_es: str
    positions: list[TyrePosition] = Field(default_factory=list)
    needs_verification: bool = False


class Inspection(_Model):
    """Everything known about one vehicle visit; what the API stores and the reports render."""

    schema_version: str = SCHEMA_VERSION
    inspection_id: ElementId
    kind: InspectionKind = InspectionKind.CHECK_IN
    created_at: datetime
    vehicle: Vehicle = Field(default_factory=Vehicle)
    tyres: list[TyreInspection] = Field(default_factory=list)
    walkaround: WalkaroundResult | None = None
    recommendations: list[AxleRecommendation] = Field(default_factory=list, description="Filled by L4.")
    notes: str | None = None

    @model_validator(mode="after")
    def _unique_positions(self) -> Self:
        positions = [t.position for t in self.tyres]
        if len(positions) != len(set(positions)):
            raise ValueError("each tyre position may appear only once")
        return self


def updated(model: M, **changes: object) -> M:
    """Copy of ``model`` with ``changes``, fully re-validated (derived fields recomputed).

    Use this instead of ``model.model_copy(update=...)``, which skips validation.
    """
    derived: frozenset[str] = getattr(type(model), "DERIVED_FIELDS", frozenset())
    return type(model).model_validate({**model.model_dump(exclude=set(derived)), **changes})


# ---------------------------------------------------------------------------------------- API / jobs

AnyResult = Annotated[TyreCodeResult | TreadResult | WalkaroundResult, Field(discriminator="level")]


class JobKind(enum.StrEnum):
    SIDEWALL = "sidewall"
    TREAD = "tread"
    WALKAROUND = "walkaround"
    REPORT = "report"


class JobState(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ApiError(_Model):
    code: str = Field(description='Machine code, e.g. "unsupported_media", "too_large", "not_found".')
    message: str
    element_id: str | None = None


class Job(_Model):
    """Slow work runs in the background; the app polls GET /jobs/{job_id}."""

    schema_version: str = SCHEMA_VERSION
    job_id: str
    kind: JobKind
    state: JobState
    progress: Unit01 = 0.0
    inspection_id: str | None = None
    result: AnyResult | None = None
    error: ApiError | None = None


class RunSummary(_Model):
    """Written by the correction script next to the per-element JSONs."""

    schema_version: str = SCHEMA_VERSION
    level: Literal[1, 2, 3, 5]
    n_elements: int = Field(ge=0)
    by_status: dict[Status, int] = Field(default_factory=dict)
    element_ids: list[str] = Field(default_factory=list)
    elapsed_s: float | None = Field(default=None, ge=0.0)
    meta: Meta


# ------------------------------------------------------------------- module interfaces (who implements)
# Real implementations are discovered by rodi/services.py under these exact names:
#   rodi.tyre.parse_tyre_code (A, L1) · rodi.tyre.read_sidewall (A, L2)
#   rodi.tread.measure_tread (B, L3)  · rodi.damage.analyse_walkaround (A, L5)
# Contract for all of them: never raise on bad input -> return a result with status unmeasurable/error.


class TyreCodeParser(Protocol):
    def __call__(self, text: str, *, element_id: str) -> TyreCodeResult: ...


class SidewallReader(Protocol):
    def __call__(
        self, images: Sequence[Path], *, element_id: str, position: TyrePosition | None = None
    ) -> TyreCodeResult: ...


class TreadMeasurer(Protocol):
    # ``zones`` (D-043): one entry per image, parallel to ``images``; ``None`` = groove unknown.
    def __call__(
        self,
        images: Sequence[Path],
        *,
        element_id: str,
        position: TyrePosition | None = None,
        zones: Sequence[TreadZone | None] | None = None,
    ) -> TreadResult: ...


class WalkaroundAnalyser(Protocol):
    def __call__(
        self, video: Path, *, element_id: str, kind: InspectionKind = InspectionKind.CHECK_IN
    ) -> WalkaroundResult: ...


# Models exported as JSON Schema for the Flutter app (python -m rodi.cli schema).
PUBLIC_MODELS: tuple[type[BaseModel], ...] = (
    TyreCodeResult,
    TreadResult,
    WalkaroundResult,
    WalkaroundDiff,
    Inspection,
    Job,
    ApiError,
    RunSummary,
)
