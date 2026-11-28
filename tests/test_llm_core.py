"""Offline tests for the provider-independent LLM core (cache, sanitizer, retry, factory)."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import BaseModel, Field, SecretStr

from rodi.config import Settings
from rodi.errors import ExternalServiceError
from rodi.llm import (
    CachedVisionClient,
    DiskCache,
    FakeLLMClient,
    ImageInput,
    LLMOutputInvalidError,
    RawResult,
    cache_key,
    get_llm_client,
    retry_transient,
    to_provider_schema,
)

SECRET = "sentinel-key-value-123"  # noqa: S105 - test sentinel
PROMPT_SENTINEL = "sentinel-prompt-text"


class Read(BaseModel):
    code: str = Field(pattern=r"^\d{4}$")
    conf: float = Field(default=0.5, ge=0, le=1)
    kind: Literal["dot"] = "dot"
    n: int = Field(default=1, gt=0, lt=10)
    note: str | None = None


class Other(BaseModel):
    code: str


class Transient(Exception):
    pass


class Permanent(Exception):
    code = 400


class StubClient(CachedVisionClient):
    def __init__(self, tmp_path: Path, replies: list[str | Exception], model: str = "m1") -> None:
        self.sleeps: list[float] = []
        super().__init__(model=model, cache_dir=tmp_path, sleep=self.sleeps.append)
        self.replies = replies
        self.prompts: list[str] = []

    @property
    def provider_name(self) -> str:
        return "stub"

    def _call_provider(
        self, *, prompt: str, images: Sequence[ImageInput], json_schema: dict[str, Any]
    ) -> RawResult:
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return RawResult(text=reply, usage={"prompt": 3})

    def _is_transient(self, exc: BaseException) -> bool:
        return isinstance(exc, Transient)


def make(tmp_path: Path, replies: list[str | Exception], model: str = "m1") -> StubClient:
    return StubClient(tmp_path, replies, model)


def call(
    client: CachedVisionClient, prompt: str = "p", images: Sequence[ImageInput] = (), version: str = "v1"
) -> Read:
    return client.generate_structured(prompt=prompt, images=images, schema=Read, prompt_version=version)


GOOD = '{"code": "2423"}'


# ---- cache ----------------------------------------------------------------------------------------


def test_cache_miss_then_hit_makes_one_provider_call(tmp_path: Path) -> None:
    client = make(tmp_path, [GOOD])
    first = call(client)
    second = call(client)
    assert first == second
    assert len(client.prompts) == 1
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_corrupt_cache_entry_is_ignored_and_rewritten(tmp_path: Path) -> None:
    client = make(tmp_path, [GOOD, GOOD])
    call(client)
    entry = next(tmp_path.glob("*.json"))
    entry.write_text("{truncated", encoding="utf-8")
    assert call(client).code == "2423"
    assert len(client.prompts) == 2
    assert json.loads(entry.read_text(encoding="utf-8"))["v"] == 1


def test_wrong_schema_cache_entry_is_ignored(tmp_path: Path) -> None:
    client = make(tmp_path, [GOOD])
    key = cache_key(provider="stub", model="m1", prompt_version="v1", prompt="p", schema=Read, images=[])
    DiskCache(tmp_path).put(key, Other(code="abc"), provider="stub", model="m1", prompt_version="v1")
    assert call(client).code == "2423"
    assert len(client.prompts) == 1


def test_atomic_write_leaves_no_temp_file_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(self: Path, target: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", boom)
    DiskCache(tmp_path).put("k", Read(code="1234"), provider="p", model="m", prompt_version="v")
    assert list(tmp_path.iterdir()) == []


def test_unwritable_cache_dir_does_not_fail_call(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    client = make(blocker / "sub", [GOOD])
    assert call(client).code == "2423"


def _key(**overrides: Any) -> str:
    base: dict[str, Any] = {
        "provider": "stub",
        "model": "m1",
        "prompt_version": "v1",
        "prompt": "p",
        "schema": Read,
        "images": [ImageInput(b"abc")],
    }
    return cache_key(**{**base, **overrides})


def test_cache_key_is_stable_and_sensitive_to_every_input() -> None:
    assert _key() == _key()
    variants = [
        _key(provider="other"),
        _key(model="m2"),
        _key(prompt_version="v2"),
        _key(prompt="q"),
        _key(schema=Other),
        _key(images=[ImageInput(b"abd")]),
        _key(images=[ImageInput(b"abc", "image/png")]),
        _key(images=[ImageInput(b"abc"), ImageInput(b"abc")]),
        _key(params="temperature=1"),
    ]
    assert len({_key(), *variants}) == len(variants) + 1


def test_cache_key_has_no_field_boundary_collisions() -> None:
    assert _key(provider="ab", model="c") != _key(provider="a", model="bc")


# ---- validation retry -------------------------------------------------------------------------------


def test_invalid_reply_retries_once_with_locations_not_values(tmp_path: Path) -> None:
    client = make(tmp_path, ['{"code": "SECRETVALUE"}', GOOD])
    assert call(client).code == "2423"
    assert len(client.prompts) == 2
    assert "code" in client.prompts[1]
    assert "SECRETVALUE" not in client.prompts[1]


def test_invalid_twice_raises_and_caches_nothing(tmp_path: Path) -> None:
    client = make(tmp_path, ["not json", '{"code": "x"}'])
    with pytest.raises(LLMOutputInvalidError, match="validation failed"):
        call(client)
    assert list(tmp_path.glob("*.json")) == []


# ---- sanitizer --------------------------------------------------------------------------------------


def _walk(node: Any) -> list[str]:
    keys: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            keys.append(k)
            keys.extend(_walk(v if k not in ("properties", "$defs") else list(v.values())))
    elif isinstance(node, list):
        for item in node:
            keys.extend(_walk(item))
    return keys


def test_sanitizer_removes_unsupported_keywords_and_is_json() -> None:
    class Outer(BaseModel):
        read: Read
        reads: list[Read]
        default: int = 3  # a property literally named "default" must survive

    schema = to_provider_schema(Outer)
    json.dumps(schema)
    keys = set(_walk(schema))
    assert not keys & {
        "default",
        "title",
        "pattern",
        "const",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "allOf",
    }
    assert "default" in schema["properties"]
    read = schema["$defs"]["Read"]["properties"]
    assert read["kind"] == {"enum": ["dot"], "type": "string"}
    assert read["n"]["minimum"] == 1 and read["n"]["maximum"] == 9
    assert read["conf"]["minimum"] == 0 and read["conf"]["maximum"] == 1
    assert {"type": "null"} in read["note"]["anyOf"]


def test_sanitizer_strips_siblings_next_to_ref() -> None:
    class Wrapper(BaseModel):
        read: Read = Read(code="1234")

    assert to_provider_schema(Wrapper)["properties"]["read"] == {"$ref": "#/$defs/Read"}


# ---- retry helper -----------------------------------------------------------------------------------


def test_retry_transient_then_success_with_growing_backoff() -> None:
    outcomes: list[Exception | str] = [Transient(), Transient(), "ok"]
    sleeps: list[float] = []

    def fn() -> str:
        item = outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    assert (
        retry_transient(
            fn,
            provider="p",
            is_transient=lambda e: isinstance(e, Transient),
            sleep=sleeps.append,
            rand=lambda: 0.0,
        )
        == "ok"
    )
    assert sleeps == [1.0, 2.0]


def test_retry_exhaustion_raises_after_max_attempts() -> None:
    calls: list[int] = []

    def fn() -> str:
        calls.append(1)
        raise Transient("secret detail")

    with pytest.raises(ExternalServiceError, match="after 3 attempts") as info:
        retry_transient(fn, provider="p", is_transient=lambda e: True, sleep=lambda s: None)
    assert len(calls) == 3
    assert "secret detail" not in str(info.value)


def test_non_transient_error_is_not_retried_and_reports_status() -> None:
    calls: list[int] = []

    def fn() -> str:
        calls.append(1)
        raise Permanent("echoed prompt")

    with pytest.raises(ExternalServiceError, match="status 400") as info:
        retry_transient(fn, provider="p", is_transient=lambda e: False, sleep=lambda s: None)
    assert len(calls) == 1
    assert "echoed prompt" not in str(info.value)


def test_client_retries_transient_then_succeeds_and_logs_no_prompt(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client = make(tmp_path, [Transient(), GOOD])
    with caplog.at_level(logging.DEBUG, logger="rodi.llm"):
        assert call(client, prompt=PROMPT_SENTINEL, images=[ImageInput(b"IMGBYTES")]).code == "2423"
    assert len(client.sleeps) == 1
    assert PROMPT_SENTINEL not in caplog.text and "IMGBYTES" not in caplog.text


# ---- factory ----------------------------------------------------------------------------------------


def _settings(**kwargs: Any) -> Settings:
    return Settings(_env_file=None, **kwargs)


def test_factory_fake_and_local() -> None:
    assert isinstance(get_llm_client(_settings(vlm_provider="fake")), FakeLLMClient)
    with pytest.raises(ExternalServiceError, match="not implemented"):
        get_llm_client(_settings(vlm_provider="local"))


def test_factory_missing_model_names_env_var() -> None:
    with pytest.raises(ExternalServiceError, match="RODI_VLM_MODEL"):
        get_llm_client(_settings(vlm_provider="gemini", gemini_api_key=SecretStr(SECRET)))


@pytest.mark.parametrize(("provider", "var"), [("gemini", "GEMINI_API_KEY"), ("openai", "OPENAI_API_KEY")])
def test_factory_missing_key_names_variable_not_value(provider: str, var: str) -> None:
    with pytest.raises(ExternalServiceError, match=var):
        get_llm_client(_settings(vlm_provider=provider, vlm_model="some-model"))


def test_adapter_construction_error_is_sanitised(monkeypatch: pytest.MonkeyPatch) -> None:
    class Boom:
        def __init__(self, **_kw: Any) -> None:
            raise RuntimeError(f"bad config {SECRET}")

    monkeypatch.setattr("rodi._llm_openai.OpenAIVisionClient", Boom)
    cfg = _settings(vlm_provider="openai", vlm_model="m", openai_api_key=SecretStr(SECRET))
    with pytest.raises(ExternalServiceError) as info:
        get_llm_client(cfg)
    assert SECRET not in str(info.value) and "RuntimeError" in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_fake_client_api_unchanged() -> None:
    fake = FakeLLMClient(responses=[GOOD])
    out = fake.generate_structured(prompt="p", images=[], schema=Read, prompt_version="v")
    assert out.code == "2423" and fake.calls == [("Read", 0, "v")] and fake.model_id == "fake"
