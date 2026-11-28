"""Position-aware OCR-confusion corrections for tyre text.

Corrections are applied only where the *slot* (digit / speed symbol) tells us what class of character must be there.
Callers must try a strict match first and use these helpers only when it fails: a string that already matches
strictly is never changed (so ``91S`` is never read as ``915``).

Confusion table (observed char -> value):
- digit slot (width, aspect, rim, load index, DOT date): ``O o``->0, ``I l i |``->1, ``S s``->5, ``B``->8, ``Z z``->2.
  Never: uppercase ``L`` (could be speed symbol L), ``G``->6, ``T``->7.
- speed-symbol slot: ``5``->S, ``0``->Q, ``1``->L, only when the observed char is not already a valid symbol.
  Never: ``8``->B (B is not a speed symbol).
- construction letter and free alphanumerics (DOT plant/size/options): no correction at all.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from rodi.contracts import Flag, FlagCode

# Observed character -> digit it was most likely meant to be (digit slots only).
DIGIT_CONFUSIONS: dict[str, str] = {
    "O": "0",
    "o": "0",
    "I": "1",
    "l": "1",
    "i": "1",
    "|": "1",
    "S": "5",
    "s": "5",
    "B": "8",
    "Z": "2",
    "z": "2",
}

# Observed digit -> speed symbol it was most likely meant to be (speed-symbol slot only).
SYMBOL_CONFUSIONS: dict[str, str] = {"5": "S", "0": "Q", "1": "L"}

# Confidence multiplier per corrected character (guess; the parser may tune it).
OCR_CONFIDENCE_FACTOR = 0.65


@dataclass(frozen=True)
class Corrected:
    """Result of a slot correction: the value plus one OCR_CORRECTION flag per changed character."""

    value: str
    flags: tuple[Flag, ...] = ()

    @property
    def n_corrections(self) -> int:
        return len(self.flags)

    @property
    def confidence_factor(self) -> float:
        return OCR_CONFIDENCE_FACTOR**self.n_corrections


def _correction_flag(observed: str, value: str, field: str) -> Flag:
    return Flag(code=FlagCode.OCR_CORRECTION, message=f"{observed}->{value} at {field}", field=field)


def correct_digits(text: str, *, field: str) -> Corrected | None:
    """Return ``text`` read as digits, or None if some character is neither a digit nor a known confusion.

    ``field`` is the contract path used in the flags (e.g. ``"width_mm"``, ``"dot.week"``). Empty text -> None.
    """
    if not text:
        return None
    chars: list[str] = []
    flags: list[Flag] = []
    for observed in text:
        if observed in "0123456789":
            chars.append(observed)
            continue
        value = DIGIT_CONFUSIONS.get(observed)
        if value is None:
            return None
        chars.append(value)
        flags.append(_correction_flag(observed, value, field))
    return Corrected("".join(chars), tuple(flags))


def correct_speed_symbol(
    char: str, valid_symbols: Collection[str], *, field: str = "speed_symbol"
) -> Corrected | None:
    """Return ``char`` as a speed symbol, repairing 5/0/1 -> S/Q/L only if ``char`` is not already valid.

    ``valid_symbols`` comes from the caller (tables.py) so this module stays table-free. The repaired symbol must be
    in ``valid_symbols`` too. Anything else -> None.
    """
    if char in valid_symbols:
        return Corrected(char)
    value = SYMBOL_CONFUSIONS.get(char)
    if value is None or value not in valid_symbols:
        return None
    return Corrected(value, (_correction_flag(char, value, field),))
