"""Offline tests for provider fallback (circuit breaker + factory wiring)."""

from __future__ import annotations

import logging
import threading
from typing import Any

import pytest
from pydantic import BaseModel, SecretStr

from rodi.config import Settings
from rodi.errors import ExternalServiceError
from rodi.llm import (
    FALLBACK_COOLDOWN_S,
    FakeLLMClient,
    FallbackVisionClient,
    LLMOutputInvalidError,
    ProviderRefusalError,
    ProviderUnavailableError,
    VisionLLM,
    get_llm_client,
    retry_transient,
)

SECRET = "sentinel-key-value-123"  # noqa: S105 - test sentinel


class Out(BaseModel):
    v: int = 1


class Named(FakeLLMClient):
    def __init__(self, name: str, responses: list[Any] | None = None) -> None:
        super().__init__(responses=responses or [])
        self.name = name

    @property
    def model_id(self) -> str:
        return self.name


class Clock:
    def __init__(self) -> None:
        self.now_s = 0.0

    def __call__(self) -> float:
        return self.now_s


def call(client: VisionLLM) -> Out:
    return client.generate_structured(prompt="p", images=[], schema=Out, prompt_version="v")


def make(primary: list[Any], fallback: list[Any]) -> tuple[FallbackVisionClient, Named, Named, Clock]:
    p, f, clock = Named("p-model", primary), Named("f-model", fallback), Clock()
    return FallbackVisionClient(p, f, clock=clock), p, f, clock


def test_primary_ok_never_calls_fallback() -> None:
    client, _, f, _ = make([Out()], [])
    assert client.model_id == "p-model"
    call(client)
    assert f.calls == [] and client.model_id == "p-model"


def test_primary_service_error_falls_back_and_reports_fallback_model(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, _, f, _ = make([ExternalServiceError("openai call failed: ServerError (status 503)")], [Out(v=2)])
    with caplog.at_level(logging.WARNING):
        assert call(client).v == 2
    assert len(f.calls) == 1 and client.model_id == "f-model"
    assert "vision provider primary failed" in caplog.text


def test_cooldown_skips_primary_then_retries_it() -> None:
    client, p, f, clock = make([ProviderUnavailableError("503"), Out(v=3)], [Out(), Out()])
    call(client)
    clock.now_s = FALLBACK_COOLDOWN_S - 1
    call(client)
    assert len(p.calls) == 1 and len(f.calls) == 2
    clock.now_s = FALLBACK_COOLDOWN_S + 1
    assert call(client).v == 3
    assert len(p.calls) == 2 and client.model_id == "p-model"


@pytest.mark.parametrize("error", [ProviderRefusalError("blocked"), LLMOutputInvalidError("bad")])
def test_content_outcomes_are_not_retried_on_fallback(error: ExternalServiceError) -> None:
    client, _, f, clock = make([error, Out()], [Out()])
    with pytest.raises(type(error)):
        call(client)
    assert f.calls == []
    call(client)  # primary not put in cooldown by a content outcome
    assert f.calls == [] and clock.now_s == 0


def test_both_fail_raises_sanitised_error() -> None:
    client, _, _, _ = make([ExternalServiceError(f"leak {SECRET}")], [ExternalServiceError(f"leak {SECRET}")])
    with pytest.raises(ExternalServiceError, match="both failed") as info:
        call(client)
    assert SECRET not in str(info.value) and info.value.__cause__ is None


def test_fallback_refusal_after_primary_failure_propagates() -> None:
    client, _, _, _ = make([ExternalServiceError("x")], [ProviderRefusalError("blocked")])
    with pytest.raises(ProviderRefusalError):
        call(client)


def test_single_non_transient_failure_uses_fallback_without_cooldown() -> None:
    client, p, f, _ = make([ExternalServiceError("x"), Out(v=4)], [Out()])
    call(client)
    assert call(client).v == 4  # primary retried immediately
    assert len(p.calls) == 2 and len(f.calls) == 1


def test_consecutive_failures_trip_the_breaker() -> None:
    client, p, f, _ = make([ExternalServiceError("x"), ExternalServiceError("y")], [Out(), Out(), Out()])
    call(client)
    call(client)
    call(client)  # breaker open: primary skipped
    assert len(p.calls) == 2 and len(f.calls) == 3


def test_success_resets_failure_streak() -> None:
    client, p, _, _ = make(
        [ExternalServiceError("x"), Out(), ExternalServiceError("y"), Out()], [Out(), Out()]
    )
    for _ in range(4):
        call(client)
    assert len(p.calls) == 4


def test_retry_transient_exhaustion_raises_provider_unavailable() -> None:
    def boom() -> None:
        raise TimeoutError

    with pytest.raises(ProviderUnavailableError):
        retry_transient(boom, provider="x", is_transient=lambda _e: True, sleep=lambda _s: None)
    with pytest.raises(ExternalServiceError) as info:
        retry_transient(boom, provider="x", is_transient=lambda _e: False, sleep=lambda _s: None)
    assert not isinstance(info.value, ProviderUnavailableError)


def test_primary_probed_once_when_fallback_fails_during_cooldown() -> None:
    client, p, _f, _ = make(
        [ProviderUnavailableError("503"), Out(v=5)], [Out(), ExternalServiceError("down")]
    )
    call(client)  # opens breaker
    assert call(client).v == 5  # fallback fails, primary probed and answers
    assert len(p.calls) == 2 and client.model_id == "p-model"


def test_both_down_during_cooldown_is_sanitised_both_failed() -> None:
    client, _, _, _ = make(
        [ProviderUnavailableError(f"503 {SECRET}"), ExternalServiceError(f"y {SECRET}")],
        [Out(), ExternalServiceError(f"z {SECRET}")],
    )
    call(client)
    with pytest.raises(ExternalServiceError, match="both failed") as info:
        call(client)
    assert SECRET not in str(info.value)


def test_model_id_is_per_thread() -> None:
    inside = threading.Barrier(2)  # both calls in flight together
    finished = threading.Barrier(2)  # both calls done before either reads model_id

    class Primary(Named):
        def generate_structured(self, **kw: Any) -> Any:
            inside.wait(timeout=5)
            if threading.current_thread().name == "failing":
                raise ExternalServiceError("boom")  # single non-transient failure: no cooldown
            return Out()

    client = FallbackVisionClient(Primary("p-model"), Named("f-model", [Out()]))
    seen: dict[str, str] = {}

    def worker() -> None:
        call(client)
        finished.wait(timeout=5)
        seen[threading.current_thread().name] = client.model_id

    threads = [threading.Thread(target=worker, name=n) for n in ("failing", "healthy")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert seen == {"failing": "f-model", "healthy": "p-model"}


# ---- factory ----------------------------------------------------------------------------------------


def cfg(**kw: Any) -> Settings:
    base: dict[str, Any] = {
        "vlm_provider": "gemini",
        "vlm_model": "g-model",
        "gemini_api_key": SecretStr(SECRET),
        "openai_api_key": SecretStr(SECRET),
        "vlm_fallback_provider": "openai",
        "vlm_fallback_model": "o-model",
    }
    return Settings(_env_file=None, **{**base, **kw})


@pytest.fixture(autouse=True)
def fake_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rodi.llm._build_provider_client", lambda s: Named(f"{s.vlm_provider}:{s.vlm_model}"))


def test_factory_without_fallback_is_unchanged() -> None:
    client = get_llm_client(cfg(vlm_fallback_provider=None, vlm_fallback_model=None))
    assert not isinstance(client, FallbackVisionClient) and client.model_id == "gemini:g-model"


def test_factory_builds_fallback_client() -> None:
    client = get_llm_client(cfg())
    assert isinstance(client, FallbackVisionClient) and client.model_id == "gemini:g-model"


@pytest.mark.parametrize("kw", [{"vlm_fallback_model": None}, {"openai_api_key": None}])
def test_misconfigured_fallback_returns_primary_with_warning(
    kw: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        client = get_llm_client(cfg(**kw))
    assert client.model_id == "gemini:g-model" and "fallback" in caplog.text
    assert SECRET not in caplog.text


def test_broken_primary_uses_fallback_alone() -> None:
    client = get_llm_client(cfg(gemini_api_key=None))
    assert client.model_id == "openai:o-model"


def test_both_broken_error_mentions_both_problems() -> None:
    with pytest.raises(ExternalServiceError) as info:
        get_llm_client(cfg(gemini_api_key=None, openai_api_key=None))
    assert "GEMINI_API_KEY" in str(info.value) and "OPENAI_API_KEY" in str(info.value)
    assert SECRET not in str(info.value)


def test_fallback_without_model_names_fallback_variable(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(ExternalServiceError) as info:
        get_llm_client(cfg(gemini_api_key=None, vlm_fallback_model=None))
    assert "RODI_VLM_FALLBACK_MODEL" in str(info.value)
    assert "RODI_VLM_MODEL " not in str(info.value).split("fallback:")[1]


def test_same_provider_ignores_fallback(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        client = get_llm_client(cfg(vlm_fallback_provider="gemini"))
    assert client.model_id == "gemini:g-model" and not isinstance(client, FallbackVisionClient)
    assert "ignored" in caplog.text
