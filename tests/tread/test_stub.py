"""Tests for the M0 tread-depth stub in rodi.tread."""

from __future__ import annotations

from pathlib import Path

from rodi.contracts import Status, TreadResult, TyrePosition
from rodi.tread import measure_tread

# ------------------------------------------------------------------------------- basic contract


def test_returns_tread_result_instance() -> None:
    """measure_tread always returns a TreadResult (Pydantic model from contracts)."""
    result = measure_tread([], element_id="tyre_FL")
    assert isinstance(result, TreadResult)


def test_status_is_unmeasurable_on_empty_input() -> None:
    """Empty image list returns UNMEASURABLE status."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.status == Status.UNMEASURABLE


def test_confidence_is_zero() -> None:
    """Stub confidence must be 0.0 (no evidence at all)."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.confidence == 0.0


def test_needs_verification_is_true() -> None:
    """UNMEASURABLE results always require human verification."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.needs_verification is True


def test_reason_is_non_empty() -> None:
    """Reason field must carry a human-readable explanation."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.reason and len(result.reason) > 0


def test_level_is_3() -> None:
    """TreadResult.level must equal 3 per the contract literal."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.level == 3


# ------------------------------------------------------------------------------- source_files


def test_source_files_populated_with_basenames() -> None:
    """Passing image Paths populates source_files with basenames only (no directory components)."""
    paths = [
        Path("/some/long/path/tread_FL_1.jpg"),
        Path("/another/dir/tread_FL_2.jpg"),
    ]
    result = measure_tread(paths, element_id="tyre_FL")
    assert result.source_files == ["tread_FL_1.jpg", "tread_FL_2.jpg"]


def test_source_files_empty_on_no_images() -> None:
    """Empty input produces an empty source_files list."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.source_files == []


# ------------------------------------------------------------------------------- position passthrough


def test_position_is_preserved() -> None:
    """The optional position argument is forwarded to the result."""
    result = measure_tread([], element_id="tyre_RL", position=TyrePosition.RL)
    assert result.position == TyrePosition.RL


def test_position_none_by_default() -> None:
    """When position is omitted it defaults to None."""
    result = measure_tread([], element_id="tyre_RR")
    assert result.position is None


# ------------------------------------------------------------------------------- service registry


def test_services_uses_real_module_not_mock() -> None:
    """get_services(use_mocks=False) must resolve measure_tread from rodi.tread, not rodi.mocks."""
    from rodi.config import get_settings
    from rodi.services import get_services

    get_settings.cache_clear()
    try:
        services = get_services(use_mocks=False)
        assert "measure_tread" not in services.mocked, (
            "measure_tread is still served by rodi/mocks.py; rodi.tread must expose it"
        )
    finally:
        get_settings.cache_clear()


def test_services_real_function_returns_tread_result() -> None:
    """The function resolved by services also returns a valid TreadResult."""
    from rodi.config import get_settings
    from rodi.services import get_services

    get_settings.cache_clear()
    try:
        services = get_services(use_mocks=False)
        result = services.measure_tread([], element_id="tyre_FL")
        assert isinstance(result, TreadResult)
        assert result.status == Status.UNMEASURABLE
    finally:
        get_settings.cache_clear()
