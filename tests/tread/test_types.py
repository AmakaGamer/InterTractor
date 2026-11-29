"""Unit tests for rodi.tread.types helpers."""

from __future__ import annotations

import pytest

from rodi.tread.types import (
    COIN_EUR1,
    COIN_EUR2,
    CoinSpec,
    coin_spec_for_reference,
)


class TestCoinSpecForReference:
    def test_coin_eur1_maps_to_euro_one_spec(self) -> None:
        assert coin_spec_for_reference("coin_eur1") is COIN_EUR1

    def test_coin_eur2_maps_to_euro_two_spec(self) -> None:
        assert coin_spec_for_reference("coin_eur2") is COIN_EUR2

    def test_euro_two_has_wider_diameter_and_thinner_rim(self) -> None:
        assert COIN_EUR2.diameter_mm > COIN_EUR1.diameter_mm
        assert COIN_EUR2.rim_mm < COIN_EUR1.rim_mm

    @pytest.mark.parametrize("token", ["COIN_EUR2", " coin_eur2 ", "Coin_Eur2"])
    def test_case_and_whitespace_insensitive(self, token: str) -> None:
        assert coin_spec_for_reference(token) is COIN_EUR2

    @pytest.mark.parametrize("token", ["", "   ", "unknown", "quarter_usd"])
    def test_empty_or_unknown_falls_back_to_euro_one(self, token: str) -> None:
        assert coin_spec_for_reference(token) is COIN_EUR1

    def test_returned_object_is_a_coin_spec(self) -> None:
        assert isinstance(coin_spec_for_reference("coin_eur2"), CoinSpec)
