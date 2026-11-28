"""Domain error hierarchy. Modules raise these internally; public entry points turn them into results."""

from __future__ import annotations


class RodiError(Exception):
    """Base of every expected Rodi Vision error."""


class InputQualityError(RodiError):
    """Input cannot be used at all (corrupt bytes, wrong format, empty file)."""


class ExternalServiceError(RodiError):
    """An AI/provider call failed. Messages must never contain keys, prompts or image data."""


class ContractError(RodiError):
    """A value does not satisfy rodi/contracts.py (bug in a producer)."""
