"""Service registry: real module implementation when it exists, mock otherwise (D-009).

Callers (CLI, API, reports) always go through :func:`get_services`; owners only need to expose a function with
the agreed name in their package ``__init__``:

    rodi.tyre.parse_tyre_code   rodi.tyre.read_sidewall   rodi.tread.measure_tread   rodi.damage.analyse_walkaround
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import NoReturn, cast

from rodi import mocks
from rodi.config import get_settings
from rodi.contracts import SidewallReader, TreadMeasurer, TyreCodeParser, WalkaroundAnalyser
from rodi.errors import RodiError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Services:
    parse_tyre_code: TyreCodeParser
    read_sidewall: SidewallReader
    measure_tread: TreadMeasurer
    analyse_walkaround: WalkaroundAnalyser
    mocked: frozenset[str]  # names served by rodi/mocks.py (shown in /health and CLI meta)


_ENTRY_POINTS: dict[str, str] = {
    "parse_tyre_code": "rodi.tyre",
    "read_sidewall": "rodi.tyre",
    "measure_tread": "rodi.tread",
    "analyse_walkaround": "rodi.damage",
}


def _resolve(name: str, use_mocks: bool) -> tuple[object, bool]:
    """Real function if its package defines it; mock only if the package/function does not exist yet.

    An ImportError raised *inside* a real module (e.g. a missing cv2) is re-raised: silently serving mock
    data in place of a broken real module would put fake values in graded output.
    """
    if use_mocks:
        return getattr(mocks, name), True
    module_name = _ENTRY_POINTS[name]
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name != module_name:  # the module exists but one of ITS imports is missing
            logger.exception("%s failed to import; %s will return error results", module_name, name)
            return _broken(module_name, exc), False
        logger.warning("%s does not exist yet: %s is served by rodi/mocks.py", module_name, name)
        return getattr(mocks, name), True
    except Exception as exc:
        logger.exception("%s failed to import; %s will return error results", module_name, name)
        return _broken(module_name, exc), False
    if not hasattr(module, name):
        logger.warning("%s.%s not defined yet: served by rodi/mocks.py", module_name, name)
        return getattr(mocks, name), True
    return getattr(module, name), False


def _broken(module_name: str, exc: Exception) -> Callable[..., NoReturn]:
    """Stand-in for a real module that exists but fails to import: every call raises (-> error result)."""
    message = f"{module_name} failed to import: {type(exc).__name__}: {exc}"

    def fail(*_args: object, **_kwargs: object) -> NoReturn:
        raise RodiError(message)

    return fail


def get_services(use_mocks: bool | None = None) -> Services:
    """Resolve every module function. ``use_mocks=None`` reads RODI_USE_MOCKS from the settings."""
    force = get_settings().use_mocks if use_mocks is None else use_mocks
    resolved = {name: _resolve(name, force) for name in _ENTRY_POINTS}
    return Services(
        parse_tyre_code=cast(TyreCodeParser, resolved["parse_tyre_code"][0]),
        read_sidewall=cast(SidewallReader, resolved["read_sidewall"][0]),
        measure_tread=cast(TreadMeasurer, resolved["measure_tread"][0]),
        analyse_walkaround=cast(WalkaroundAnalyser, resolved["analyse_walkaround"][0]),
        mocked=frozenset(name for name, (_, is_mock) in resolved.items() if is_mock),
    )
