"""Tests for rodi/tread/zones.py — stage 4 zone assignment."""

from __future__ import annotations

import pytest

from rodi.contracts import TreadZone
from rodi.tread.types import Groove
from rodi.tread.zones import assign_zones

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_groove(index: int, x_centre: int, y: int = 100) -> Groove:
    """Create a Groove whose axis midpoint is at x_centre."""
    half_w = 5
    return Groove(
        index=index,
        axis_p1=(x_centre - half_w, y),
        axis_p2=(x_centre + half_w, y),
        width_px=10.0,
        rib_top_y_mean=float(y),
    )


# ---------------------------------------------------------------------------
# Acceptance criteria
# ---------------------------------------------------------------------------


def test_three_grooves_all_zones_assigned() -> None:
    """AC-1: 3 grooves at 100, 500, 900 with w=1000 → all three zones."""
    g0 = make_groove(0, 100)
    g1 = make_groove(1, 500)
    g2 = make_groove(2, 900)
    result = assign_zones([g0, g1, g2], image_width=1000)

    assert set(result.keys()) == {TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER}
    assert result[TreadZone.INNER].index == 0
    assert result[TreadZone.CENTRE].index == 1
    assert result[TreadZone.OUTER].index == 2


def test_four_grooves_centre_picks_closer() -> None:
    """AC-2: 4 grooves at 100, 400, 600, 900 with w=1000.

    inner=100, outer=900; centre picks 400 (|400-500|=100 < |600-500|=100 is a
    tie, tie-break by index → 400 wins as it has index 1 < 2).
    """
    g0 = make_groove(0, 100)
    g1 = make_groove(1, 400)
    g2 = make_groove(2, 600)
    g3 = make_groove(3, 900)
    result = assign_zones([g0, g1, g2, g3], image_width=1000)

    assert set(result.keys()) == {TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER}
    assert result[TreadZone.INNER].index == 0
    assert result[TreadZone.OUTER].index == 3
    # Both 400 and 600 are equidistant from 500; tie-break picks lower index (1).
    assert result[TreadZone.CENTRE].index == 1


def test_two_grooves_inner_and_outer() -> None:
    """AC-3: 2 grooves at 100, 900 with w=1000 → inner + outer only."""
    g0 = make_groove(0, 100)
    g1 = make_groove(1, 900)
    result = assign_zones([g0, g1], image_width=1000)

    assert set(result.keys()) == {TreadZone.INNER, TreadZone.OUTER}
    assert result[TreadZone.INNER].index == 0
    assert result[TreadZone.OUTER].index == 1


def test_one_groove_centre() -> None:
    """AC-4: 1 groove at 500 with w=1000 → centre only."""
    g0 = make_groove(0, 500)
    result = assign_zones([g0], image_width=1000)

    assert set(result.keys()) == {TreadZone.CENTRE}
    assert result[TreadZone.CENTRE].index == 0


def test_empty_grooves() -> None:
    """AC-5: empty input → empty dict."""
    assert assign_zones([], image_width=1000) == {}


def test_two_grooves_same_inner_third_drops_one() -> None:
    """AC-6: two grooves in the inner third → only the nearer-to-centroid one kept."""
    # Inner third: [0, 333.33). Centroid ≈ 166.7.
    # g0 at 100 is farther (|100-167|=67), g1 at 200 is nearer (|200-167|=33).
    g0 = make_groove(0, 100)
    g1 = make_groove(1, 200)
    result = assign_zones([g0, g1], image_width=1000)

    assert TreadZone.INNER in result
    assert result[TreadZone.INNER].index == 1  # 200 is closer to centroid 167
    assert TreadZone.CENTRE not in result
    assert TreadZone.OUTER not in result


def test_values_are_from_input_list() -> None:
    """AC-7: every value in the result is an element of the input list."""
    grooves = [make_groove(i, x) for i, x in enumerate([50, 400, 850])]
    result = assign_zones(grooves, image_width=1000)

    for zone, groove in result.items():
        assert isinstance(zone, TreadZone)
        assert groove in grooves


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_groove_on_boundary_between_first_and_second_third() -> None:
    """x exactly at w/3 falls into the centre third (boundary is exclusive on inner side)."""
    # w=900 → w/3=300. x=300 falls in [300, 600) = centre.
    g0 = make_groove(0, 300)
    result = assign_zones([g0], image_width=900)
    assert TreadZone.CENTRE in result


def test_groove_on_last_pixel() -> None:
    """x at image_width-1 falls in the outer third."""
    g0 = make_groove(0, 999)
    result = assign_zones([g0], image_width=1000)
    assert TreadZone.OUTER in result


def test_many_grooves_all_zones_covered() -> None:
    """With 5 grooves spread across the frame, all three zones are assigned."""
    grooves = [make_groove(i, x) for i, x in enumerate([50, 150, 500, 800, 950])]
    result = assign_zones(grooves, image_width=1000)
    assert set(result.keys()) == {TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER}


def test_invalid_image_width_raises() -> None:
    """image_width <= 0 raises ValueError."""
    with pytest.raises(ValueError):
        assign_zones([make_groove(0, 50)], image_width=0)


def test_no_groove_assigned_twice_with_four_inputs() -> None:
    """Each groove appears at most once across the returned zones (>= 3 path)."""
    grooves = [make_groove(i, x) for i, x in enumerate([100, 300, 700, 900])]
    result = assign_zones(grooves, image_width=1000)
    ids = [id(g) for g in result.values()]
    assert len(ids) == len(set(ids))
