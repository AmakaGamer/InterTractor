"""Provider-neutral vision-model interface (D-002). Every model call in the repo goes through here.

Contents: the ``VisionLLM`` protocol, ``FakeLLMClient`` for tests, and the provider-independent core that real
adapters (Gemini, OpenAI) build on: ``CachedVisionClient`` (cache -> retry -> validate -> cache), ``DiskCache``,
``to_provider_schema`` and ``retry_transient``. Provider SDKs are imported lazily inside adapters only.
See .claude/rules/llm-client.md. Messages/logs never contain keys, prompts, image bytes or response bodies.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import random
import tempfile
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from rodi.config import Settings, get_settings
from rodi.errors import ExternalServiceError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")

# Named constants (source: plan A-llm-client.md; guesses until the first eval).
TIMEOUT_S = 60.0  # per-call timeout, rule llm-client.md "e.g. 60 s"
MAX_ATTEMPTS = 3  # transient-error attempts, rule llm-client.md
BACKOFF_BASE_S = 1.0  # delay = base * 2**n + jitter(0..base)
TEMPERATURE = 0.0  # determinism; cache is the real reproducibility mechanism
_CACHE_FORMAT_VERSION = 1
_JITTER_SEED = 0  # standards: seed every RNG
FALLBACK_COOLDOWN_S = 300.0  # guess: how long a failed primary is skipped before being probed again
FALLBACK_TRIP_FAILURES = 2  # guess: consecutive non-transient primary failures before the breaker opens


@dataclass(frozen=True)
class ImageInput:
    """One image (already decoded/resized by the caller) sent to the model."""

    data: bytes
    mime_type: str = "image/jpeg"


class VisionLLM(Protocol):
    """Ask a vision model for a response validated against ``schema`` (a Pydantic model)."""

    def generate_structured(
        self, *, prompt: str, images: Sequence[ImageInput], schema: type[T], prompt_version: str
    ) -> T: ...

    @property
    def model_id(self) -> str: ...


@dataclass
class FakeLLMClient:
    """Test double: returns queued responses (models, raw JSON strings or exceptions) in order."""

    responses: list[BaseModel | str | Exception] = field(default_factory=list)
    calls: list[tuple[str, int, str]] = field(default_factory=list)  # (schema name, n images, prompt version)
    on_call: Callable[[str], None] | None = None

    @property
    def model_id(self) -> str:
        return "fake"

    def generate_structured(
        self, *, prompt: str, images: Sequence[ImageInput], schema: type[T], prompt_version: str
    ) -> T:
        self.calls.append((schema.__name__, len(images), prompt_version))
        if self.on_call is not None:
            self.on_call(prompt)
        if not self.responses:
            raise ExternalServiceError("FakeLLMClient: no queued response")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, str):
            return schema.model_validate_json(response)
        return schema.model_validate(response.model_dump())


# --------------------------------------------------------------------------------------------------
# Schema sanitizer


_DROPPED_KEYWORDS = frozenset({"default", "title", "pattern", "discriminator"})
_SCHEMA_VALUED_MAPS = frozenset({"properties", "$defs", "definitions", "patternProperties"})


def to_provider_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema for ``schema`` restricted to the subset providers accept (pure, JSON-serialisable).

    Drops ``default/title/pattern/discriminator``, turns ``const`` into a one-value ``enum``, unwraps
    single-item ``allOf``, strips keys next to ``$ref`` and converts integer ``exclusive*`` bounds. Dropped
    constraints are NOT lost: the reply is re-validated by Pydantic afterwards.
    """
    sanitized = _sanitize(schema.model_json_schema())
    return sanitized if isinstance(sanitized, dict) else {}


def _sanitize(node: Any) -> Any:
    if isinstance(node, list):
        return [_sanitize(item) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return {"$ref": node["$ref"]}
    all_of = node.get("allOf")
    if isinstance(all_of, list) and len(all_of) == 1 and isinstance(all_of[0], dict):
        merged = {**{k: v for k, v in node.items() if k != "allOf"}, **all_of[0]}
        return _sanitize(merged)
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROPPED_KEYWORDS:
            continue
        if key == "const":
            out["enum"] = [value]
        elif key in ("exclusiveMinimum", "exclusiveMaximum"):
            _convert_exclusive_bound(out, node, key, value)
        elif key in _SCHEMA_VALUED_MAPS and isinstance(value, dict):
            out[key] = {name: _sanitize(sub) for name, sub in value.items()}
        else:
            out[key] = _sanitize(value)
    return out


def _convert_exclusive_bound(out: dict[str, Any], node: dict[str, Any], key: str, value: Any) -> None:
    """Integer exclusive bounds become inclusive ones; float bounds have no safe equivalent and are dropped."""
    if node.get("type") != "integer" or isinstance(value, bool) or not isinstance(value, int):
        return
    if key == "exclusiveMinimum":
        out["minimum"] = max(value + 1, out.get("minimum", value + 1), node.get("minimum", value + 1))
    else:
        out["maximum"] = min(value - 1, out.get("maximum", value - 1), node.get("maximum", value - 1))


# --------------------------------------------------------------------------------------------------
# Retry helper


def _status_code(exc: BaseException) -> int | None:
    for attr in ("code", "status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def describe_error(provider: str, exc: BaseException) -> str:
    """Safe one-line description (class name and HTTP status only; ``str(exc)`` may echo request data)."""
    code = _status_code(exc)
    suffix = f" (status {code})" if code is not None else ""
    return f"{provider} call failed: {type(exc).__name__}{suffix}"


def retry_transient(
    call: Callable[[], R],
    *,
    provider: str,
    is_transient: Callable[[BaseException], bool],
    sleep: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] | None = None,
    max_attempts: int = MAX_ATTEMPTS,
    backoff_base_s: float = BACKOFF_BASE_S,
) -> R:
    """Run ``call``; retry transient errors with exponential backoff + jitter, else raise ExternalServiceError.

    ``ExternalServiceError`` raised by ``call`` passes through untouched (adapters already sanitised it).
    Non-transient errors are not retried. The raised message has class name and status only.
    """
    jitter = rand if rand is not None else random.Random(_JITTER_SEED).random  # noqa: S311 - jitter only
    for attempt in range(1, max_attempts + 1):
        try:
            return call()
        except ExternalServiceError:
            raise
        except Exception as exc:
            transient = is_transient(exc)
            if not transient or attempt == max_attempts:
                suffix = f" after {attempt} attempts" if transient else ""
                message = describe_error(provider, exc) + suffix
                raise (ProviderUnavailableError if transient else ExternalServiceError)(message) from None
            delay_s = backoff_base_s * 2 ** (attempt - 1) + jitter() * backoff_base_s
            logger.warning(
                "%s transient error %s; retry %d in %.1fs", provider, type(exc).__name__, attempt, delay_s
            )
            sleep(delay_s)
    raise ExternalServiceError(f"{provider} call failed: no attempts made")  # max_attempts < 1


# --------------------------------------------------------------------------------------------------
# Disk cache


def _hash_fields(fields: Sequence[bytes]) -> str:
    digest = hashlib.sha256()
    for item in fields:
        digest.update(len(item).to_bytes(8, "big"))
        digest.update(item)
    return digest.hexdigest()


def cache_key(
    *,
    provider: str,
    model: str,
    prompt_version: str,
    prompt: str,
    schema: type[BaseModel],
    images: Sequence[ImageInput],
    params: str = f"temperature={TEMPERATURE}",
) -> str:
    """sha256 over length-prefixed fields: provider, model, prompt version + text hash, schema, params, images."""
    schema_hash = hashlib.sha256(json.dumps(schema.model_json_schema(), sort_keys=True).encode()).hexdigest()
    fields = [
        provider.encode(),
        model.encode(),
        prompt_version.encode(),
        hashlib.sha256(prompt.encode()).hexdigest().encode(),
        schema.__name__.encode(),
        schema_hash.encode(),
        params.encode(),
    ]
    for image in images:
        fields.append(hashlib.sha256(image.data).hexdigest().encode())
        fields.append(image.mime_type.encode())
    return _hash_fields(fields)


class DiskCache:
    """``<dir>/<key>.json`` entries holding validated model output. I/O problems never fail a call."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def path_for(self, key: str) -> Path:
        return self._dir / f"{key}.json"

    def get(self, key: str, schema: type[T]) -> T | None:
        """Cached validated model, or None on miss/corrupt/wrong-schema entry (warning logged with path only)."""
        path = self.path_for(key)
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            if entry["v"] != _CACHE_FORMAT_VERSION:
                raise ValueError("cache format version mismatch")
            return schema.model_validate_json(entry["response"])
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, ValidationError):
            logger.warning("ignoring unreadable cache entry %s", path)
            return None

    def put(self, key: str, value: BaseModel, *, provider: str, model: str, prompt_version: str) -> None:
        """Atomically write an entry (temp file in the same dir + ``os.replace``). Failures are logged only."""
        entry = {
            "v": _CACHE_FORMAT_VERSION,
            "provider": provider,
            "model": model,
            "prompt_version": prompt_version,
            "schema": type(value).__name__,
            "response": value.model_dump_json(),
        }
        tmp_name: str | None = None
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=self._dir, prefix=".tmp-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(entry, handle, sort_keys=True)
            Path(tmp_name).replace(self.path_for(key))
            tmp_name = None
        except OSError:
            logger.warning("could not write cache entry %s", self.path_for(key))
        finally:
            if tmp_name is not None:
                with contextlib.suppress(OSError):
                    Path(tmp_name).unlink()


# --------------------------------------------------------------------------------------------------
# Shared client core


@dataclass(frozen=True)
class RawResult:
    """What an adapter returns after its own finish-reason check: reply text plus usage for logging."""

    text: str
    usage: Mapping[str, int] = field(default_factory=dict)  # e.g. prompt/candidates/thoughts tokens
    response_id: str | None = None


class ProviderRefusalError(ExternalServiceError):
    """The provider declined to answer (safety/recitation/policy block): not a transport failure, not retried."""


class ProviderUnavailableError(ExternalServiceError):
    """Transient errors (429/5xx/timeouts) persisted through every retry: the provider is down or overloaded."""


class LLMOutputInvalidError(ExternalServiceError):
    """The model answered, but its output failed schema validation even after the corrective retry."""


def _validation_summary(exc: ValidationError) -> str:
    """Locations and error types only: never input values (they may echo image text)."""
    parts = sorted(
        {f"{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['type']}" for err in exc.errors()}
    )
    return "; ".join(parts[:10])


class CachedVisionClient(ABC):
    """Template for real providers. Adapters implement ``provider_name``, ``_call_provider``, ``_is_transient``.

    Flow: cache lookup -> provider call (retry transient) -> Pydantic validation -> one corrective retry on
    invalid output -> cache write of validated output only. Failures raise ``ExternalServiceError``.
    """

    def __init__(
        self,
        *,
        model: str,
        cache_dir: Path,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._model = model
        self._cache = DiskCache(cache_dir)
        self._sleep = sleep
        self._clock = clock

    @property
    def model_id(self) -> str:
        return self._model

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Short lowercase provider id used in cache keys, logs and error messages."""

    @abstractmethod
    def _call_provider(
        self, *, prompt: str, images: Sequence[ImageInput], json_schema: dict[str, Any]
    ) -> RawResult:
        """One provider request. Must check finish/block reasons and raise ExternalServiceError (sanitised)."""

    @abstractmethod
    def _is_transient(self, exc: BaseException) -> bool:
        """True for retryable provider errors (429, 5xx, timeouts, connection errors)."""

    def generate_structured(
        self, *, prompt: str, images: Sequence[ImageInput], schema: type[T], prompt_version: str
    ) -> T:
        key = cache_key(
            provider=self.provider_name,
            model=self._model,
            prompt_version=prompt_version,
            prompt=prompt,
            schema=schema,
            images=images,
        )
        cached = self._cache.get(key, schema)
        if cached is not None:
            logger.info(
                "llm cache hit provider=%s model=%s schema=%s",
                self.provider_name,
                self._model,
                schema.__name__,
            )
            return cached
        started_s = self._clock()
        result = self._call_validated(prompt, images, schema)
        self._cache.put(
            key, result, provider=self.provider_name, model=self._model, prompt_version=prompt_version
        )
        logger.info(
            "llm cache miss provider=%s model=%s prompt_version=%s schema=%s images=%d latency_s=%.2f",
            self.provider_name,
            self._model,
            prompt_version,
            schema.__name__,
            len(images),
            self._clock() - started_s,
        )
        return result

    def _call_validated(self, prompt: str, images: Sequence[ImageInput], schema: type[T]) -> T:
        json_schema = to_provider_schema(schema)
        raw = self._request(prompt, images, json_schema)
        try:
            return schema.model_validate_json(raw.text)
        except ValidationError as first:
            logger.warning("llm reply failed validation (%s); retrying once", _validation_summary(first))
            correction = (
                f"{prompt}\n\nYour previous reply failed validation: {_validation_summary(first)}. "
                "Reply again with valid JSON only."
            )
        raw = self._request(correction, images, json_schema)
        try:
            return schema.model_validate_json(raw.text)
        except ValidationError:
            raise LLMOutputInvalidError("schema validation failed after retry") from None

    def _request(self, prompt: str, images: Sequence[ImageInput], json_schema: dict[str, Any]) -> RawResult:
        raw = retry_transient(
            lambda: self._call_provider(prompt=prompt, images=images, json_schema=json_schema),
            provider=self.provider_name,
            is_transient=self._is_transient,
            sleep=self._sleep,
        )
        logger.info(
            "llm response provider=%s model=%s usage=%s response_id=%s",
            self.provider_name,
            self._model,
            dict(raw.usage),
            raw.response_id,
        )
        return raw


# --------------------------------------------------------------------------------------------------
# Provider fallback


class FallbackVisionClient:
    """Primary provider with automatic fallback and a circuit breaker. Thread-safe (shared by API threads).

    A primary ``ExternalServiceError`` sends that call to the fallback. Refusals and invalid output are content
    outcomes and propagate: switching provider would be provider-shopping. The breaker opens (primary skipped for
    ``cooldown_s``) immediately on ``ProviderUnavailableError`` (transient retries exhausted) or after
    ``trip_failures`` consecutive other failures. If the fallback fails while the primary was skipped, the
    primary is tried once before giving up.
    ``model_id`` is the plain model id (same form as non-fallback clients) of the client that answered the last
    call *made by the calling thread*; before any call it is the primary's.
    """

    def __init__(
        self,
        primary: VisionLLM,
        fallback: VisionLLM,
        *,
        cooldown_s: float = FALLBACK_COOLDOWN_S,
        trip_failures: int = FALLBACK_TRIP_FAILURES,
        clock: Callable[[], float] = time.monotonic,
        primary_name: str = "primary",
        fallback_name: str = "fallback",
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._cooldown_s = cooldown_s
        self._trip_failures = trip_failures
        self._clock = clock
        self._names = (primary_name, fallback_name)
        self._lock = threading.Lock()
        self._skip_primary_until_s: float | None = None
        self._consecutive_failures = 0
        self._local = threading.local()  # .answerer: the client that answered this thread's last call

    @property
    def model_id(self) -> str:
        return self._answerer().model_id

    @property
    def primary_model_id(self) -> str:
        """Model id of the primary provider (lets callers tell that the fallback answered)."""
        return self._primary.model_id

    def _answerer(self) -> VisionLLM:
        answerer: VisionLLM = getattr(self._local, "answerer", self._primary)
        return answerer

    def generate_structured(
        self, *, prompt: str, images: Sequence[ImageInput], schema: type[T], prompt_version: str
    ) -> T:
        primary_error: ExternalServiceError | None = None
        if self._primary_available():
            try:
                return self._try_primary(prompt, images, schema, prompt_version)
            except (ProviderRefusalError, LLMOutputInvalidError):
                raise
            except ExternalServiceError as exc:
                primary_error = exc
        try:
            result = self._fallback.generate_structured(
                prompt=prompt, images=images, schema=schema, prompt_version=prompt_version
            )
        except (ProviderRefusalError, LLMOutputInvalidError):
            raise
        except ExternalServiceError as exc:
            if primary_error is None:  # primary was skipped: probe it once before giving up
                try:
                    return self._try_primary(prompt, images, schema, prompt_version)
                except (ProviderRefusalError, LLMOutputInvalidError):
                    raise
                except ExternalServiceError as probe_exc:
                    primary_error = probe_exc
            raise ExternalServiceError(
                f"vision providers {self._names[0]} and {self._names[1]} both failed "
                f"({type(primary_error).__name__}, {type(exc).__name__})"
            ) from None
        self._local.answerer = self._fallback
        return result

    def _try_primary(self, prompt: str, images: Sequence[ImageInput], schema: type[T], version: str) -> T:
        try:
            result = self._primary.generate_structured(
                prompt=prompt, images=images, schema=schema, prompt_version=version
            )
        except (ProviderRefusalError, LLMOutputInvalidError):
            self._local.answerer = self._primary
            raise
        except ExternalServiceError as exc:
            self._record_primary_failure(exc)
            raise
        self._local.answerer = self._primary
        with self._lock:
            self._consecutive_failures = 0
            self._skip_primary_until_s = None
        return result

    def _record_primary_failure(self, exc: ExternalServiceError) -> None:
        with self._lock:
            self._consecutive_failures += 1
            trip = (
                isinstance(exc, ProviderUnavailableError) or self._consecutive_failures >= self._trip_failures
            )
            if trip:
                self._skip_primary_until_s = self._clock() + self._cooldown_s
        logger.warning(
            "vision provider %s failed (%s); using %s%s",
            self._names[0],
            type(exc).__name__,
            self._names[1],
            f" for the next {self._cooldown_s:.0f}s" if trip else " for this call",
        )

    def _primary_available(self) -> bool:
        with self._lock:
            until_s = self._skip_primary_until_s
        return until_s is None or self._clock() >= until_s


# --------------------------------------------------------------------------------------------------
# Factory

_KEY_ENV = {"gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY"}


def _check_provider_config(cfg: Settings, *, model_var: str = "RODI_VLM_MODEL") -> None:
    """Raise ExternalServiceError (naming the variable, never a value) if the real provider is unusable."""
    provider = cfg.vlm_provider
    if not cfg.vlm_model:
        raise ExternalServiceError(f"{model_var} is not set")
    key = cfg.gemini_api_key if provider == "gemini" else cfg.openai_api_key
    if key is None or not key.get_secret_value():
        raise ExternalServiceError(f"{_KEY_ENV[provider]} is not set")


def _try_build(cfg: Settings, *, model_var: str) -> tuple[VisionLLM | None, ExternalServiceError | None]:
    try:
        _check_provider_config(cfg, model_var=model_var)
        return _build_provider_client(cfg), None
    except ExternalServiceError as exc:
        return None, exc


def get_llm_client(settings: Settings | None = None) -> VisionLLM:
    """Client for ``settings.vlm_provider`` (default: process settings), with optional provider fallback.

    ``fake`` -> FakeLLMClient; ``local`` -> not implemented; real providers need RODI_VLM_MODEL and their API
    key (errors name the variable, never a value). With ``vlm_fallback_provider`` set the result is a
    ``FallbackVisionClient``; a misconfigured fallback is dropped with a warning, and a misconfigured primary is
    replaced by a working fallback. If both are unusable the error names both problems.
    SDKs are imported lazily by the adapter builders.
    """
    cfg = settings if settings is not None else get_settings()
    if cfg.vlm_provider == "fake":
        return FakeLLMClient()
    if cfg.vlm_provider == "local":
        raise ExternalServiceError("local vision provider is not implemented")
    fallback_cfg = _fallback_settings(cfg)
    primary, primary_exc = _try_build(cfg, model_var="RODI_VLM_MODEL")
    if fallback_cfg is None:
        if primary is None:
            raise primary_exc or ExternalServiceError("vision provider is not configured")
        return primary
    fallback, fallback_exc = _try_build(fallback_cfg, model_var="RODI_VLM_FALLBACK_MODEL")
    if primary is None and fallback is None:
        raise ExternalServiceError(f"primary: {primary_exc}; fallback: {fallback_exc}")
    if primary is None:
        logger.warning(
            "primary vision provider %s unavailable (%s); using fallback", cfg.vlm_provider, primary_exc
        )
        assert fallback is not None  # noqa: S101 - both-None handled above
        return fallback
    if fallback is None:
        logger.warning("fallback vision provider %s ignored (%s)", fallback_cfg.vlm_provider, fallback_exc)
        return primary
    return FallbackVisionClient(
        primary, fallback, primary_name=cfg.vlm_provider, fallback_name=fallback_cfg.vlm_provider
    )


def _fallback_settings(cfg: Settings) -> Settings | None:
    """Settings that make ``_build_provider_client`` build the fallback, or None if no usable fallback is set."""
    if cfg.vlm_fallback_provider is None:
        return None
    if cfg.vlm_fallback_provider == cfg.vlm_provider:
        logger.warning("RODI_VLM_FALLBACK_PROVIDER equals RODI_VLM_PROVIDER; fallback ignored")
        return None
    return cfg.model_copy(
        update={"vlm_provider": cfg.vlm_fallback_provider, "vlm_model": cfg.vlm_fallback_model}
    )


def _build_provider_client(settings: Settings) -> VisionLLM:
    """Build the adapter for ``settings.vlm_provider``; the provider module (and its SDK) is imported lazily."""
    provider = settings.vlm_provider
    key = settings.gemini_api_key if provider == "gemini" else settings.openai_api_key
    if key is None or settings.vlm_model is None:  # get_llm_client already checked; keeps mypy honest
        raise ExternalServiceError("vision provider is not configured")
    kwargs: dict[str, Any] = {
        "api_key": key.get_secret_value(),
        "model": settings.vlm_model,
        "cache_dir": Path(settings.llm_cache_dir),
    }
    try:
        if provider == "gemini":
            from rodi._llm_gemini import GeminiVisionClient

            gemini: VisionLLM = GeminiVisionClient(**kwargs)
            return gemini
        if provider == "openai":
            from rodi._llm_openai import OpenAIVisionClient

            openai: VisionLLM = OpenAIVisionClient(**kwargs)
            return openai
    except ExternalServiceError:
        raise
    except Exception as exc:  # SDK constructors may echo the key or config in their message
        raise ExternalServiceError(describe_error(str(provider), exc)) from None
    raise ExternalServiceError(f"unknown vision provider: {provider}")
