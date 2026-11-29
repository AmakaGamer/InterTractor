"""Pure validation of vision-model sidewall reads (Level 2): decode, agree, merge, status/confidence.

No I/O, no LLM calls, no image code. Step 4 (``rodi.tyre.sidewall``) calls, in order:
``decode_read`` per model read -> ``needs_reread`` (on_doubt policy) -> ``combine_reads`` (<= 3 reads of one
image) -> ``merge_images`` (all images of one tyre) -> ``build_result`` (``TyreCodeResult(level=2)``).

The model's text is untrusted: every region is decoded by the L1 parser and only parsed values are used. A value
the parser rejects becomes ``None`` + a flag, never a guess. Confidence is computed from model confidence (capped by
legibility) x parser field confidence x agreement x quality penalties, then combined by ``rodi.tyre.policy``.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Final, Literal, TypeAlias

from rodi.contracts import (
    DotCode,
    Flag,
    FlagCode,
    Meta,
    Status,
    TyreCodeResult,
    TyreMarking,
    TyrePosition,
    TyreSpec,
)
from rodi.tyre import policy
from rodi.tyre.parser import decode_tyre_text, render_normalized, sanitize_text
from rodi.tyre.vlm_schema import ImageProblem, Legibility, SidewallRead, TextRegion

GroupKind = Literal["size", "dot", "markings"]

MAX_READS: Final[int] = 3  # self-consistency budget per image (plan section 3)
REREAD_MIN_CONFIDENCE: Final[float] = (
    0.7  # model confidence below this triggers a re-read (guess, calibrate at step 6)
)
PARTIAL_CONFIDENCE_CAP: Final[float] = (
    0.6  # partially legible text never counts as more (guess, calibrate at step 6)
)
QUALITY_FACTOR: Final[float] = 0.9  # per penalised image problem (guess, calibrate at step 6)
OMISSION_FACTOR: Final[float] = 0.8  # value seen in some reads, absent in others (guess, calibrate at step 6)
MAJORITY_FACTOR: Final[float] = 0.8  # 2-of-3 majority over a conflicting read (guess, calibrate at step 6)
DOT_REPAIR_FACTOR: Final[float] = (
    0.8  # "DOT" keyword added to a bare 4-digit date (guess, calibrate at step 6)
)
DISAGREE_OVERALL_FACTOR: Final[float] = (
    0.8  # any unresolved/majority disagreement (guess, calibrate at step 6)
)
_SERVICE_FIELDS: Final[tuple[str, ...]] = (
    "load_index", "load_index_dual", "load_kg", "load_kg_dual", "speed_symbol", "speed_kmh",
)  # fmt: skip
IMAGE_DOMINANCE_RATIO: Final[float] = (
    2.0  # photos of one tyre disagree: a value needs 2x the summed confidence of any other (guess; D-025)
)
L2_OK_MIN_CONFIDENCE: Final[float] = (
    0.55  # calibrated on the dev photos (D-030): no wrong size/DOT value at or above it; first error at 0.40
)
METHOD: Final[str] = "vlm_sidewall"

_PENALISED: Final[frozenset[ImageProblem]] = frozenset(
    {
        ImageProblem.BLURRY, ImageProblem.GLARE, ImageProblem.PARTIAL_VIEW, ImageProblem.OCCLUDED,
        ImageProblem.DIRTY, ImageProblem.TOO_DARK, ImageProblem.TOO_BRIGHT, ImageProblem.TOO_FAR,
    }
)  # fmt: skip
_PROBLEM_FLAG: Final[dict[ImageProblem, FlagCode]] = {
    ImageProblem.BLURRY: FlagCode.BLURRY,
    ImageProblem.GLARE: FlagCode.GLARE,
    ImageProblem.TOO_DARK: FlagCode.UNDEREXPOSED,
    ImageProblem.TOO_BRIGHT: FlagCode.OVEREXPOSED,
    ImageProblem.PARTIAL_VIEW: FlagCode.PARTIAL_VIEW,
    ImageProblem.OCCLUDED: FlagCode.OCCLUDED,
    ImageProblem.DIRTY: FlagCode.DIRTY,
    ImageProblem.TOO_FAR: FlagCode.LOW_RESOLUTION,
    ImageProblem.NOT_A_TYRE: FlagCode.OBJECT_NOT_FOUND,
}
_DOUBT_FLAGS: Final[frozenset[FlagCode]] = frozenset({FlagCode.OCR_CORRECTION, FlagCode.PARSE_AMBIGUOUS})
_DOT_WORD: Final[re.Pattern[str]] = re.compile(r"\bDOT\b", re.IGNORECASE)
# A dot_line without the word DOT: a bare 4-digit date, or a TIN body (up to 4 short groups) ending in one.
_BARE_DATE: Final[re.Pattern[str]] = re.compile(r"(?:[A-Z0-9]{1,6}\s+){0,4}\d{4}", re.IGNORECASE)
_MARKINGS_CARRIER: Final[str] = (
    "205/55R16 91V"  # only spec.markings of the decoding are used, never this size
)
_REPAIR_MESSAGE: Final[str] = "DOT keyword not visible"


@dataclass(frozen=True)
class GroupResult:
    """One field group (size / dot / markings) of one read, one image or the merged tyre.

    ``key`` is the agreement key (None = not parsed). ``value`` is the parsed ``TyreSpec`` (size) or ``DotCode``.
    """

    kind: GroupKind
    text: str | None
    key: Hashable | None
    value: TyreSpec | DotCode | None
    field_confidence: dict[str, float]
    flags: tuple[Flag, ...]
    legibility: Legibility | None
    model_confidence: float
    confidence: float
    source: str | None = None
    support: int = 1  # number of independent reads (or images) that agree on ``key``

    @property
    def parsed(self) -> bool:
        return self.key is not None


@dataclass(frozen=True)
class ImageDecoding:
    """Decoded groups of one model read, or of the agreed result of several reads of one image."""

    sidewall_visible: bool
    image_problems: frozenset[ImageProblem]
    size: GroupResult
    dot: GroupResult
    markings: GroupResult


MergedTyre: TypeAlias = ImageDecoding  # merged groups over all images of one tyre (input of ``build_result``)


# --------------------------------------------------------------------------- helpers
def _flag_sort_key(flag: Flag) -> tuple[str, str, str]:
    return (flag.code.value, flag.field or "", flag.message or "")


def dedupe_flags(flags: Iterable[Flag]) -> tuple[Flag, ...]:
    """Unique flags (by code, message, field) in a stable sorted order."""
    unique = {(f.code, f.message, f.field): f for f in flags}
    return tuple(sorted(unique.values(), key=_flag_sort_key))


def _is_dot_field(name: str | None) -> bool:
    return name is not None and (name == "dot" or name.startswith("dot."))


def _usable(region: TextRegion | None) -> bool:
    return (
        region is not None
        and region.legibility is not Legibility.UNREADABLE
        and bool(region.text and region.text.strip())
    )


def _cap(region: TextRegion) -> float:
    return (
        min(region.confidence, PARTIAL_CONFIDENCE_CAP)
        if region.legibility is Legibility.PARTIAL
        else region.confidence
    )


def _quality(problems: frozenset[ImageProblem]) -> float:
    return QUALITY_FACTOR ** len(problems & _PENALISED)


def _empty(kind: GroupKind, flags: tuple[Flag, ...] = ()) -> GroupResult:
    return GroupResult(kind, None, None, None, {}, flags, None, 0.0, 0.0)


def _scale_conf(values: dict[str, float], cap: float, factor: float) -> dict[str, float]:
    return {k: round(min(v, cap) * factor, 4) for k, v in values.items()}


def _rejected(kind: GroupKind, flags: tuple[Flag, ...]) -> tuple[Flag, ...]:
    """Add PARSE_AMBIGUOUS when the parser rejected a read without already saying why."""
    if any(f.code in policy.BLOCKING_FLAGS for f in flags):
        return flags
    return (*flags, Flag(code=FlagCode.PARSE_AMBIGUOUS, message="text rejected by the parser", field=kind))


# --------------------------------------------------------------------------- decode one read
def _size_group(region: TextRegion | None, factor: float, ref: date) -> GroupResult:
    if region is None or not _usable(region):
        return _empty("size")
    text = sanitize_text(region.text or "")
    decoding = decode_tyre_text(text, reference_date=ref)
    flags = tuple(f for f in decoding.flags if not _is_dot_field(f.field))
    spec = decoding.spec
    key = render_normalized(spec) if spec is not None else None
    cap = _cap(region)
    if spec is None or key is None:
        return GroupResult("size", text, None, None, {}, _rejected("size", flags), region.legibility,
                           region.confidence, round(cap * factor, 4))  # fmt: skip
    conf = {k: v for k, v in decoding.field_confidence.items() if not _is_dot_field(k)}
    return GroupResult("size", text, key, spec, _scale_conf(conf, cap, factor), flags, region.legibility,
                       region.confidence, round(cap * factor, 4))  # fmt: skip


def _dot_text(region: TextRegion) -> tuple[str, bool]:
    """Decodable text and whether the missing DOT keyword was repaired (bare date or TIN body ending in one)."""
    text = sanitize_text(region.text or "").strip()
    # clear or partial (unreadable regions never get here): partial is already capped by _cap(); measured on our
    # dev photos, the model often marks a sharp DOT close-up as partial when the word DOT is outside the frame.
    if not _DOT_WORD.search(text) and _BARE_DATE.fullmatch(text):
        return f"DOT {text}", True
    return text, False


def _dot_group(region: TextRegion | None, factor: float, ref: date) -> GroupResult:
    if region is None or not _usable(region):
        return _empty("dot")
    text = sanitize_text(region.text or "")
    decode_text, repaired = _dot_text(region)
    decoding = decode_tyre_text(decode_text, reference_date=ref)
    flags = [f for f in decoding.flags if _is_dot_field(f.field)]
    if repaired:
        flags.append(Flag(code=FlagCode.OTHER, message=_REPAIR_MESSAGE, field="dot"))
    dot = decoding.spec.dot if decoding.spec is not None else None
    cap = _cap(region)
    group_conf = round(cap * factor * (DOT_REPAIR_FACTOR if repaired else 1.0), 4)
    if dot is None or dot.week is None:
        return GroupResult("dot", text, None, None, {}, _rejected("dot", tuple(flags)), region.legibility,
                           region.confidence, group_conf)  # fmt: skip
    conf = {k: v for k, v in decoding.field_confidence.items() if _is_dot_field(k)}
    scaled = _scale_conf(conf, cap, factor * (DOT_REPAIR_FACTOR if repaired else 1.0))
    return GroupResult("dot", text, (dot.week, dot.year), dot, scaled, tuple(flags), region.legibility,
                       region.confidence, group_conf)  # fmt: skip


def _markings_group(regions: Sequence[TextRegion], factor: float, ref: date) -> GroupResult:
    usable = [r for r in regions if _usable(r)]
    if not usable:
        return _empty("markings")
    text = " ".join(sanitize_text(r.text or "") for r in usable)
    decoding = decode_tyre_text(f"{_MARKINGS_CARRIER} {text}", reference_date=ref)
    marks = frozenset(decoding.spec.markings) if decoding.spec is not None else frozenset()
    cap = min(_cap(r) for r in usable)
    conf = round(cap * factor, 4)
    if not marks:
        return replace(_empty("markings"), text=text)
    legibility = (
        Legibility.PARTIAL if any(r.legibility is Legibility.PARTIAL for r in usable) else Legibility.CLEAR
    )
    return GroupResult("markings", text, marks, None, {"markings": conf}, (), legibility,
                       min(r.confidence for r in usable), conf)  # fmt: skip


def decode_read(read: SidewallRead, *, reference_date: date | None = None) -> ImageDecoding:
    """Decode one model read with the L1 parser. Text of a read with ``sidewall_visible=False`` is ignored."""
    ref = reference_date or date.today()
    problems = frozenset(read.image_problems)
    if not read.sidewall_visible:
        return ImageDecoding(False, problems, _empty("size"), _empty("dot"), _empty("markings"))
    factor = _quality(problems)
    return ImageDecoding(
        True,
        problems,
        _size_group(read.size_line, factor, ref),
        _dot_group(read.dot_line, factor, ref),
        _markings_group(read.markings, factor, ref),
    )


# --------------------------------------------------------------------------- re-read policy
def _doubtful(group: GroupResult) -> bool:
    """A present size/DOT region the model or the parser is not sure about."""
    if group.text is None:
        return False
    if group.legibility is Legibility.PARTIAL or "?" in group.text:
        return True
    if group.model_confidence < REREAD_MIN_CONFIDENCE:
        return True
    codes = {f.code for f in group.flags}
    if codes & _DOUBT_FLAGS:
        return True
    return not group.parsed and FlagCode.DOT_AMBIGUOUS not in codes


def needs_reread(read: ImageDecoding) -> bool:
    """on_doubt policy: re-read on rejected size text, ``?``, partial legibility, low model confidence, doubtful DOT.

    Never for a photo the model says shows no tyre sidewall, nor for an absent size region (``size_line=null``,
    e.g. a DOT close-up): a re-read cannot invent text that is not in the frame.
    """
    if not read.sidewall_visible or ImageProblem.NOT_A_TYRE in read.image_problems:
        return False
    return _doubtful(read.size) or _doubtful(read.dot)


# --------------------------------------------------------------------------- agreement across reads of one image
def _rank(group: GroupResult) -> tuple[float, float, str, str]:
    return (
        min(group.field_confidence.values(), default=0.0),
        group.confidence,
        group.text or "",
        group.source or "",
    )


def _best(groups: Sequence[GroupResult]) -> GroupResult:
    return max(groups, key=_rank)


def _scaled(group: GroupResult, factor: float, extra: Sequence[Flag]) -> GroupResult:
    return replace(
        group,
        field_confidence={k: round(v * factor, 4) for k, v in group.field_confidence.items()},
        confidence=round(group.confidence * factor, 4),
        flags=dedupe_flags((*group.flags, *extra)),
    )


def _carry(groups: Sequence[GroupResult], extra: Sequence[Flag] = ()) -> GroupResult:
    """No parsed value: keep a text (for the transcription) and the union of the flags."""
    with_text = [g for g in groups if g.text is not None]
    base = with_text[0] if with_text else groups[0]
    flags = dedupe_flags([f for g in groups for f in g.flags] + list(extra))
    return replace(base, key=None, value=None, field_confidence={}, flags=flags)


def _combine_markings(groups: Sequence[GroupResult]) -> GroupResult:
    """Markings are an optional extra: keep only those every read saw; never READS_DISAGREE, never blocks ok."""
    parsed = [g for g in groups if g.parsed]
    if not parsed:
        return _carry(groups)
    common = frozenset.intersection(*(_marks(g) for g in groups))
    if len(parsed) == len(groups) and all(_marks(g) == common for g in parsed):
        return replace(_best(parsed), support=len(parsed))
    dropped = Flag(
        code=FlagCode.METHODS_DISAGREE, message="markings differ between reads; only common ones kept",
        field="markings",
    )  # fmt: skip
    if not common:
        return _carry(groups, [dropped])
    keep = _best([g for g in parsed if _marks(g) >= common])
    return replace(keep, key=common, flags=dedupe_flags((*keep.flags, dropped)), support=len(parsed))


def _combine_group(groups: Sequence[GroupResult]) -> GroupResult:
    kind = groups[0].kind
    if kind == "markings":
        return _combine_markings(groups)
    parsed = [g for g in groups if g.parsed]
    if not parsed:
        return _carry(groups)
    votes = Counter(g.key for g in parsed).most_common()
    top_key, top_votes = votes[0]
    if len(votes) == 1:
        if len(parsed) == len(groups):
            return replace(_best(parsed), support=len(parsed))
        omitted = Flag(code=FlagCode.FIELD_MISSING, message="omitted in some reads", field=kind)
        return replace(_scaled(_best(parsed), OMISSION_FACTOR, [omitted]), support=len(parsed))
    if top_votes >= 2 and top_votes > votes[1][1]:
        winner = _best([g for g in parsed if g.key == top_key])
        majority = Flag(code=FlagCode.READS_DISAGREE, message="majority of reads", field=kind)
        return replace(_scaled(winner, MAJORITY_FACTOR, [majority]), support=top_votes)
    return _carry(
        groups, [Flag(code=FlagCode.READS_DISAGREE, message="reads disagree, no majority", field=kind)]
    )


def combine_reads(reads: Sequence[ImageDecoding]) -> ImageDecoding:
    """Agree 1-3 reads of ONE image per field group (2-of-3 majority; no majority -> None + READS_DISAGREE).

    Raises ``ValueError`` on an empty sequence; more than ``MAX_READS`` reads are ignored beyond the first three.
    """
    if not reads:
        raise ValueError("combine_reads needs at least one read")
    used = list(reads[:MAX_READS])
    return ImageDecoding(
        any(r.sidewall_visible for r in used),
        frozenset().union(*(r.image_problems for r in used)),
        _combine_group([r.size for r in used]),
        _combine_group([r.dot for r in used]),
        _combine_group([r.markings for r in used]),
    )


def _prefer_group(first: GroupResult, upright: GroupResult) -> GroupResult:
    if first.parsed and upright.parsed and first.key == upright.key:
        return _combine_group([first, upright])  # two views agree: corroborated (support 2)
    if not upright.parsed:
        return first
    if not first.parsed:
        return upright
    flag = Flag(
        code=FlagCode.READS_DISAGREE,
        message="upright re-read differs from the first read",
        field=upright.kind,
    )
    return _scaled(upright, MAJORITY_FACTOR, [flag])


def prefer_upright(first: ImageDecoding, upright: ImageDecoding) -> ImageDecoding:
    """Combine a read of the photo with a read of the same photo turned so its text is upright (D-028).

    Agreement corroborates; on a conflict the upright read wins (it saw the text the right way up) but keeps
    ``reads_disagree`` and a lower confidence; a group only one read parsed is taken from that read.
    """
    return ImageDecoding(
        first.sidewall_visible or upright.sidewall_visible,
        first.image_problems | upright.image_problems,
        _prefer_group(first.size, upright.size),
        _prefer_group(first.dot, upright.dot),
        upright.markings if upright.markings.parsed else first.markings,
    )


# --------------------------------------------------------------------------- image-level quality (imageprep)
_FLAG_PROBLEM: Final[dict[FlagCode, ImageProblem]] = {
    FlagCode.BLURRY: ImageProblem.BLURRY,
    FlagCode.GLARE: ImageProblem.GLARE,
    FlagCode.UNDEREXPOSED: ImageProblem.TOO_DARK,
    FlagCode.OVEREXPOSED: ImageProblem.TOO_BRIGHT,
    FlagCode.LOW_RESOLUTION: ImageProblem.TOO_FAR,
}


def quality_problems(flags: Iterable[Flag]) -> frozenset[ImageProblem]:
    """Model-vocabulary image problems equivalent to the quality flags of ``rodi.tyre.imageprep``."""
    return frozenset(_FLAG_PROBLEM[f.code] for f in flags if f.code in _FLAG_PROBLEM)


def apply_image_quality(decoding: ImageDecoding, problems: frozenset[ImageProblem]) -> ImageDecoding:
    """Penalise one image's confidences for measured problems the model did not already report (deduped)."""
    new = (problems - decoding.image_problems) & _PENALISED
    union = decoding.image_problems | problems
    if not decoding.sidewall_visible or not new:
        return replace(decoding, image_problems=union)
    factor = QUALITY_FACTOR ** len(new)
    return ImageDecoding(
        True,
        union,
        _scaled(decoding.size, factor, ()),
        _scaled(decoding.dot, factor, ()),
        _scaled(decoding.markings, factor, ()),
    )


# --------------------------------------------------------------------------- merge across images of one tyre
def _marks(group: GroupResult) -> frozenset[TyreMarking]:
    return group.key if isinstance(group.key, frozenset) else frozenset()


def _merge_single(items: Sequence[tuple[str, GroupResult]]) -> GroupResult:
    """Size or DOT over several images: one/agreeing -> take the best; conflicting -> None + READS_DISAGREE."""
    kind = items[0][1].kind
    parsed = [replace(g, source=name) for name, g in items if g.parsed]
    unparsed = [g for _, g in items if not g.parsed]
    if not parsed:
        return _carry([g for _, g in items])
    if kind == "size" and len(parsed) > 1:
        voted = _vote_size(parsed)
        if voted is None:
            flag = Flag(code=FlagCode.READS_DISAGREE, message="images disagree", field=kind)
            return _carry([g for _, g in items], [flag])
        kept = [f for g in unparsed for f in g.flags if f.code is FlagCode.READS_DISAGREE]
        return replace(voted, flags=dedupe_flags((*voted.flags, *kept)))
    if len({g.key for g in parsed}) > 1:
        flag = Flag(code=FlagCode.READS_DISAGREE, message="images disagree", field=kind)
        dominant = _dominant_value(parsed)
        if dominant is None:
            return _carry([g for _, g in items], [flag])
        return _scaled(dominant[0], dominant[1], [flag])
    winner = _best(parsed)
    kept = [f for g in unparsed for f in g.flags if f.code is FlagCode.READS_DISAGREE]
    support = sum(g.support for g in parsed)  # agreeing images corroborate each other
    return replace(winner, flags=dedupe_flags((*winner.flags, *kept)), support=support)


def _dominant(
    groups: Sequence[GroupResult], key: Callable[[GroupResult], Hashable]
) -> tuple[list[GroupResult], float] | None:
    """Groups sharing the value whose summed confidence is >= ``IMAGE_DOMINANCE_RATIO`` x any other's, + its share.

    One bad photo of a tyre (too far, glare) must not veto the good ones; a close call gives None.
    """
    by_key: dict[Hashable, list[GroupResult]] = {}
    for g in groups:
        by_key.setdefault(key(g), []).append(g)
    scores = sorted(((sum(g.confidence for g in gs), k) for k, gs in by_key.items()), key=lambda t: -t[0])
    top, top_key = scores[0]
    second = scores[1][0] if len(scores) > 1 else 0.0
    total = sum(score for score, _ in scores)
    if top <= 0 or top < IMAGE_DOMINANCE_RATIO * second:
        return None
    return by_key[top_key], top / total


def _dominant_value(parsed: Sequence[GroupResult]) -> tuple[GroupResult, float] | None:
    """Whole-key vote (DOT): the dominant value's best group, with support summed over agreeing images."""
    found = _dominant(parsed, lambda g: g.key)
    if found is None:
        return None
    agreeing, share = found
    return replace(_best(agreeing), support=sum(g.support for g in agreeing)), share


def _spec(g: GroupResult) -> TyreSpec:
    if not isinstance(g.value, TyreSpec):
        raise TypeError("size group without a TyreSpec value")
    return g.value


def _core_key(g: GroupResult) -> Hashable:
    s = _spec(g)
    return (s.vehicle_class, s.width_mm, s.aspect_ratio, s.construction, s.rim_in)


def _service_key(g: GroupResult) -> Hashable:
    s = _spec(g)
    return (s.load_index, s.load_index_dual, s.speed_symbol)


def _without_service(g: GroupResult) -> GroupResult:
    """The same size with load index and speed symbol removed (photos disagree on them)."""
    spec = _spec(g).model_copy(update=dict.fromkeys(_SERVICE_FIELDS) | {"speed_is_minimum": False})
    spec = spec.model_copy(update={"normalized": render_normalized(spec)})
    conf = {k: v for k, v in g.field_confidence.items() if k not in _SERVICE_FIELDS}
    return replace(g, key=spec.normalized, value=spec, field_confidence=conf)


def _vote_size(parsed: Sequence[GroupResult]) -> GroupResult | None:
    """Size over several images, voted in two tiers (D-026): the core size, then load index + speed symbol.

    Only images that agree on the core vote on the service description, and an image that shows no service
    description does not vote against one. A service conflict without a dominant value drops only those fields.
    """
    core = _dominant(parsed, _core_key)
    if core is None:
        return None
    agreeing, core_share = core
    shown = [g for g in agreeing if _service_key(g) != (None, None, None)]
    service = _dominant(shown, _service_key) if shown else None
    if service is not None:
        supporters, service_share = service
        winner = replace(_best(supporters), support=sum(g.support for g in supporters))
    else:
        service_share = 1.0
        winner = replace(_without_service(_best(agreeing)), support=sum(g.support for g in agreeing))
    disagree = core_share < 1.0 or service_share < 1.0 or (bool(shown) and service is None)
    if not disagree:
        return winner
    flag = Flag(code=FlagCode.READS_DISAGREE, message="images disagree", field="size")
    return _scaled(winner, core_share * service_share, [flag])


def _merge_markings(items: Sequence[tuple[str, GroupResult]]) -> GroupResult:
    parsed = [(name, g) for name, g in items if g.parsed]
    if not parsed:
        return _carry([g for _, g in items])
    marks = frozenset().union(*(_marks(g) for _, g in parsed))
    texts = list(dict.fromkeys(g.text for _, g in parsed if g.text))
    conf = min(g.confidence for _, g in parsed)
    return GroupResult(
        "markings", " ".join(texts), marks, None, {"markings": min(g.field_confidence["markings"] for _, g in parsed)},
        dedupe_flags([f for _, g in parsed for f in g.flags]), None,
        min(g.model_confidence for _, g in parsed), conf, ",".join(name for name, _ in parsed),
        min(g.support for _, g in parsed),
    )  # fmt: skip


def merge_images(images: Sequence[tuple[str, ImageDecoding]]) -> MergedTyre:
    """Merge the per-image results of one tyre (``(basename, ImageDecoding)``); order does not matter.

    A field read in one image only is taken with provenance (``GroupResult.source``); markings are unioned.
    """
    if not images:
        raise ValueError("merge_images needs at least one image")
    named = sorted(images, key=lambda item: item[0])
    return MergedTyre(
        any(img.sidewall_visible for _, img in named),
        frozenset().union(*(img.image_problems for _, img in named)),
        _merge_single([(n, img.size) for n, img in named]),
        _merge_single([(n, img.dot) for n, img in named]),
        _merge_markings([(n, img.markings) for n, img in named]),
    )


# --------------------------------------------------------------------------- final status / confidence
def _problem_flags(merged: MergedTyre) -> list[Flag]:
    flags = [Flag(code=_PROBLEM_FLAG[p], message=f"image problem: {p.value}") for p in merged.image_problems]
    if not merged.sidewall_visible:
        flags.append(Flag(code=FlagCode.OBJECT_NOT_FOUND, message="no tyre sidewall visible"))
    return flags


def _missing_flags(merged: MergedTyre) -> list[Flag]:
    flags: list[Flag] = []
    for group in (merged.size, merged.dot):
        if not group.parsed:
            flags.append(
                Flag(code=FlagCode.FIELD_MISSING, message=f"{group.kind} not read", field=group.kind)
            )
    return flags


def _final_flags(merged: MergedTyre) -> tuple[Flag, ...]:
    group_flags = [f for g in (merged.size, merged.dot, merged.markings) for f in g.flags]
    return dedupe_flags([*group_flags, *_problem_flags(merged), *_missing_flags(merged)])


def _transcription(merged: MergedTyre) -> str | None:
    parts = [g.text for g in (merged.size, merged.dot, merged.markings) if g.text]
    return " | ".join(parts) if parts else None


def _build_spec(merged: MergedTyre, raw: str | None) -> TyreSpec | None:
    dot = merged.dot.value if isinstance(merged.dot.value, DotCode) else None
    size = merged.size.value if isinstance(merged.size.value, TyreSpec) else None
    found = _marks(merged.markings) | frozenset(size.markings if size is not None else ())
    marks = [m for m in TyreMarking if m in found]  # enum order: deterministic
    if size is not None:
        return size.model_copy(update={"raw": raw or "", "dot": dot, "markings": marks})
    if dot is not None and dot.year is not None:
        return TyreSpec(raw=raw or "", dot=dot, markings=marks)
    return None


def _unusable_reason(merged: MergedTyre) -> str:
    if not merged.sidewall_visible:
        return "no tyre sidewall visible in the photo(s)"
    parts = ["no readable tyre size or dated DOT"]
    if merged.image_problems:
        parts.append("image problems: " + ", ".join(sorted(p.value for p in merged.image_problems)))
    if any(g.text for g in (merged.size, merged.dot)):
        parts.append("text read but rejected by the parser")
    else:
        parts.append("regions unreadable or absent")
    return "; ".join(parts)


def _field_confidence(merged: MergedTyre) -> dict[str, float]:
    out: dict[str, float] = {}
    for group in (merged.size, merged.dot, merged.markings):
        out.update(group.field_confidence)
    return out


def _blocks_ok(flag: Flag, merged: MergedTyre) -> bool:
    """Flags that keep an L2 result from ``ok`` (D-030). A DOT that is simply not in the photo(s) does not: it is
    reported as missing (the DOT is on one side of the tyre only). A DOT read but omitted by some read still does."""
    if flag.code is FlagCode.FIELD_MISSING and flag.field == "dot" and not merged.dot.parsed:
        return False
    return flag.code in policy.BLOCKING_FLAGS or flag.code in (FlagCode.READS_DISAGREE, FlagCode.OTHER)


def _is_ok(merged: MergedTyre, confidence: float, flags: Sequence[Flag]) -> bool:
    """ok = a size was read, nothing blocks, and the calibrated confidence reaches ``L2_OK_MIN_CONFIDENCE``."""
    blocked = any(_blocks_ok(f, merged) for f in flags)
    partial = any(g.parsed and g.legibility is Legibility.PARTIAL for g in (merged.size, merged.dot))
    return merged.size.parsed and confidence >= L2_OK_MIN_CONFIDENCE and not blocked and not partial


def _verification_reason(merged: MergedTyre, flags: Sequence[Flag]) -> str:
    causes = {f.code.value for f in flags if _blocks_ok(f, merged)}
    if any(g.parsed and g.legibility is Legibility.PARTIAL for g in (merged.size, merged.dot)):
        causes.add("partly legible")
    if not merged.size.parsed:
        causes.add("size not read")
    return "needs verification: " + ", ".join(sorted(causes) or ["low confidence"])


def _with_provenance(meta: Meta, merged: MergedTyre) -> Meta:
    extra = dict(meta.extra)
    for group in (merged.size, merged.dot, merged.markings):
        if group.source is not None:
            extra[f"{group.kind}_from"] = group.source
    return meta.model_copy(update={"extra": extra})


def build_result(
    merged: MergedTyre,
    *,
    element_id: str,
    position: TyrePosition | None,
    source_files: Sequence[str],
    meta: Meta,
) -> TyreCodeResult:
    """Final ``TyreCodeResult(level=2)``. Nothing usable -> ``unmeasurable`` with a reason (never a made-up value).

    ``meta`` comes from the caller (model, prompt version, hashes, elapsed); provenance keys are added to ``extra``.
    """
    flags = _final_flags(merged)
    raw = _transcription(merged)
    spec = _build_spec(merged, raw)
    common = {"level": 2, "element_id": element_id, "position": position, "flags": list(flags),
              "transcription": raw, "source_files": list(source_files)}  # fmt: skip
    if spec is None:
        return TyreCodeResult(status=Status.UNMEASURABLE, confidence=0.0, needs_verification=True,
                              reason=_unusable_reason(merged), meta=meta, **common)  # fmt: skip
    fc = _field_confidence(merged)
    confidence = policy.overall_confidence(fc, flags)
    if any(f.code is FlagCode.READS_DISAGREE for f in flags):
        confidence = round(confidence * DISAGREE_OVERALL_FACTOR, 2)
    ok = _is_ok(merged, confidence, flags)
    reason = None if ok else _verification_reason(merged, flags)
    return TyreCodeResult(status=Status.OK if ok else Status.LOW_CONFIDENCE, confidence=confidence,
                          needs_verification=not ok, reason=reason, spec=spec, field_confidence=fc,
                          meta=_with_provenance(meta, merged), **common)  # fmt: skip
