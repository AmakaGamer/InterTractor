"""Tests for the tyre lookup tables."""

from __future__ import annotations

import itertools

import pytest

from rodi.tyre.tables import (
    LOAD_INDEX_KG,
    LOAD_INDEX_MAX,
    LOAD_INDEX_MIN,
    SPEED_KMH,
    SPEED_RANK,
    Y_PAREN_MIN_KMH,
    ZR_MIN_KMH,
    load_kg,
    speed_kmh,
)

# Values from the RODI slides (.claude/rules/level-1-2-sidewall.md).
SLIDE_LOADS = {
    80: 450, 82: 475, 84: 500, 85: 515, 86: 530, 87: 545, 88: 560, 89: 580, 90: 600,
    91: 615, 92: 630, 93: 650, 94: 670, 95: 690, 96: 710, 97: 730, 98: 750, 99: 775,
    100: 800, 101: 825, 102: 850, 103: 875, 104: 900, 105: 925, 106: 950, 107: 975,
    108: 1000, 109: 1030, 110: 1060,
}  # fmt: skip

# gov.uk MOT manual Appendix B, twin-fitment load (2 x kg) for indices 70..130 in order.
GOV_UK_PAIR_KG = [
    670, 690, 710, 730, 750, 774, 800, 824, 850, 874,
    900, 924, 950, 974, 1000, 1030, 1060, 1090, 1120, 1160,
    1200, 1230, 1260, 1300, 1340, 1380, 1420, 1460, 1500, 1550,
    1600, 1650, 1700, 1750, 1800, 1850, 1900, 1950, 2000, 2060,
    2120, 2180, 2240, 2300, 2360, 2430, 2500, 2570, 2640, 2720,
    2800, 2900, 3000, 3100, 3200, 3300, 3400, 3500, 3600, 3700, 3800,
]  # fmt: skip

SLIDE_SPEEDS = {
    "L": 120, "M": 130, "N": 140, "P": 150, "Q": 160, "R": 170, "S": 180,
    "T": 190, "U": 200, "H": 210, "V": 240, "W": 270, "Y": 300,
}  # fmt: skip


@pytest.mark.parametrize(("index", "kg"), sorted(SLIDE_LOADS.items()))
def test_slide_load_values(index: int, kg: int) -> None:
    assert load_kg(index) == kg


def test_full_range_present_and_strictly_increasing() -> None:
    assert sorted(LOAD_INDEX_KG) == list(range(LOAD_INDEX_MIN, LOAD_INDEX_MAX + 1))
    values = [LOAD_INDEX_KG[i] for i in range(LOAD_INDEX_MIN, LOAD_INDEX_MAX + 1)]
    assert len(values) == 71
    assert all(a < b for a, b in itertools.pairwise(values))


def test_matches_gov_uk_oracle() -> None:
    indices = range(70, 131)
    assert len(GOV_UK_PAIR_KG) == len(indices)
    for index, pair_kg in zip(indices, GOV_UK_PAIR_KG, strict=True):
        assert abs(2 * LOAD_INDEX_KG[index] - pair_kg) <= 2, index


@pytest.mark.parametrize("index", [-1, 0, 59, 131, 279, 1000])
def test_load_out_of_range_is_none(index: int) -> None:
    assert load_kg(index) is None


@pytest.mark.parametrize(("symbol", "kmh"), sorted(SLIDE_SPEEDS.items()))
def test_slide_speed_values(symbol: str, kmh: int) -> None:
    assert speed_kmh(symbol) == kmh


def test_h_ranks_between_u_and_v() -> None:
    assert SPEED_RANK["U"] < SPEED_RANK["H"] < SPEED_RANK["V"]
    assert SPEED_RANK["H"] == SPEED_RANK["U"] + 1
    assert SPEED_KMH["U"] < SPEED_KMH["H"] < SPEED_KMH["V"]


def test_speed_rank_is_consistent_with_kmh() -> None:
    ordered = sorted(SPEED_KMH, key=lambda s: SPEED_RANK[s])
    speeds = [SPEED_KMH[s] for s in ordered]
    assert speeds == sorted(speeds)
    assert len(set(SPEED_RANK.values())) == len(SPEED_KMH)


def test_low_speed_symbols_and_case_insensitive() -> None:
    assert speed_kmh("A1") == 5
    assert speed_kmh("a8") == 40
    assert speed_kmh(" v ") == 240


@pytest.mark.parametrize("symbol", ["", "X", "Z", "ZR", "A9", "(Y)", "0"])
def test_unknown_speed_symbol_is_none(symbol: str) -> None:
    assert speed_kmh(symbol) is None


def test_zr_and_paren_y_thresholds() -> None:
    assert SPEED_KMH["V"] == ZR_MIN_KMH
    assert SPEED_KMH["Y"] == Y_PAREN_MIN_KMH
    assert "Z" not in SPEED_KMH
