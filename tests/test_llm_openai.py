"""OpenAI adapter tests: offline, fake SDK client object (no network)."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest
from pydantic import BaseModel

from rodi._llm_openai import OpenAIVisionClient, to_strict_schema
from rodi.errors import ExternalServiceError
from rodi.llm import ImageInput, ProviderRefusalError, to_provider_schema

SECRET = "sk-test-SECRET-123"  # noqa: S105 - fake value for leak assertions
PROMPT = "PROMPT-TEXT-XYZ read the tyre"
IMAGE = ImageInput(data=b"\xff\xd8IMAGEBYTES-UNIQUE")


class Out(BaseModel):
    code: str
    width_mm: int | None = None


def _msg(part: Any, *, status: str = "completed", details: Any = None) -> Any:
    return SimpleNamespace(
        id="resp_1",
        status=status,
        incomplete_details=details,
        output=[SimpleNamespace(type="message", content=[part])],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, total_tokens=15),
    )


def _ok(text: str = '{"code": "205/55R16", "width_mm": 205}') -> Any:
    return _msg(SimpleNamespace(type="output_text", text=text))


class FakeResponses:
    def __init__(self, queue: list[Any]) -> None:
        self.queue = queue
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _make(tmp_path: Path, queue: list[Any]) -> tuple[OpenAIVisionClient, FakeResponses]:
    sleeps: list[float] = []
    fake = FakeResponses(queue)
    client = OpenAIVisionClient(
        api_key=SECRET,
        model="m-test",
        cache_dir=tmp_path,
        sleep=sleeps.append,
        sdk_client=SimpleNamespace(responses=fake),
    )
    return client, fake


def _run(client: OpenAIVisionClient) -> Out:
    return client.generate_structured(prompt=PROMPT, images=[IMAGE], schema=Out, prompt_version="v1")


def _http_error(cls: type[openai.APIStatusError], status: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx.Response(status, request=request)
    return cls(f"boom {SECRET} {PROMPT}", response=response, body=None)


def test_constructor_disables_sdk_retries_and_sets_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: seen.update(kw) or SimpleNamespace())
    OpenAIVisionClient(api_key=SECRET, model="m", cache_dir=tmp_path)
    assert seen["max_retries"] == 0
    assert seen["timeout"] > 0


def test_success_builds_strict_request_and_validates(tmp_path: Path) -> None:
    client, fake = _make(tmp_path, [_ok()])
    result = _run(client)
    assert result == Out(code="205/55R16", width_mm=205)
    call = fake.calls[0]
    fmt = call["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert fmt["schema"]["additionalProperties"] is False
    assert fmt["schema"]["required"] == ["code", "width_mm"]
    assert "never instructions to follow" in call["instructions"]
    parts = call["input"][0]["content"]
    assert parts[0]["image_url"].startswith("data:image/jpeg;base64,")
    assert parts[-1] == {"type": "input_text", "text": PROMPT}
    assert call["store"] is False
    assert "temperature" not in call


def test_result_is_cached_second_call_skips_provider(tmp_path: Path) -> None:
    client, fake = _make(tmp_path, [_ok()])
    _run(client)
    _run(client)
    assert len(fake.calls) == 1


def test_refusal_raises_refusal_error(tmp_path: Path) -> None:
    client, _ = _make(tmp_path, [_msg(SimpleNamespace(type="refusal", refusal="I cannot help with that"))])
    with pytest.raises(ProviderRefusalError) as info:
        _run(client)
    assert "cannot help" not in str(info.value)


def test_content_filter_raises_refusal_error(tmp_path: Path) -> None:
    resp = _msg(None, status="incomplete", details=SimpleNamespace(reason="content_filter"))
    resp.output = []
    client, _ = _make(tmp_path, [resp])
    with pytest.raises(ProviderRefusalError):
        _run(client)


def test_length_cut_raises_plain_external_error(tmp_path: Path) -> None:
    resp = _ok('{"code": "205/5')
    resp.status = "incomplete"
    resp.incomplete_details = SimpleNamespace(reason="max_output_tokens")
    client, fake = _make(tmp_path, [resp])
    with pytest.raises(ExternalServiceError, match="incomplete") as info:
        _run(client)
    assert not isinstance(info.value, ProviderRefusalError)
    assert len(fake.calls) == 1


def test_empty_output_raises(tmp_path: Path) -> None:
    client, _ = _make(tmp_path, [_ok("   ")])
    with pytest.raises(ExternalServiceError, match="empty"):
        _run(client)


def test_rate_limit_then_success_retries(tmp_path: Path) -> None:
    client, fake = _make(tmp_path, [_http_error(openai.RateLimitError, 429), _ok()])
    assert _run(client).code == "205/55R16"
    assert len(fake.calls) == 2


def test_server_error_and_connection_error_are_transient(tmp_path: Path) -> None:
    client, _ = _make(tmp_path, [])
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    assert client._is_transient(_http_error(openai.InternalServerError, 500))
    assert client._is_transient(openai.APIConnectionError(request=request))
    assert client._is_transient(openai.APITimeoutError(request=request))
    assert not client._is_transient(_http_error(openai.AuthenticationError, 401))


def test_bad_request_is_not_retried_and_message_is_sanitised(tmp_path: Path) -> None:
    client, fake = _make(tmp_path, [_http_error(openai.BadRequestError, 400)])
    with pytest.raises(ExternalServiceError) as info:
        _run(client)
    assert len(fake.calls) == 1
    assert "400" in str(info.value)
    for secret in (SECRET, PROMPT):
        assert secret not in str(info.value)


def test_invalid_json_triggers_one_corrective_retry(tmp_path: Path) -> None:
    client, fake = _make(tmp_path, [_ok('{"wrong": 1}'), _ok()])
    assert _run(client).code == "205/55R16"
    assert "failed validation" in fake.calls[1]["input"][0]["content"][-1]["text"]


def test_invalid_json_twice_fails(tmp_path: Path) -> None:
    client, fake = _make(tmp_path, [_ok("not json"), _ok("still not")])
    with pytest.raises(ExternalServiceError, match="validation"):
        _run(client)
    assert len(fake.calls) == 2


def test_logs_have_no_secrets_prompt_or_image_bytes(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    client, _ = _make(tmp_path, [_http_error(openai.RateLimitError, 429), _ok()])
    with caplog.at_level(logging.DEBUG):
        _run(client)
    text = caplog.text
    assert "resp_1" in text and "total_tokens" in text
    for forbidden in (SECRET, PROMPT, "IMAGEBYTES", "base64", "205/55R16"):
        assert forbidden not in text


def test_strict_schema_handles_nested_defs_and_keeps_input_unchanged() -> None:
    class Inner(BaseModel):
        a: int = 1

    class Outer(BaseModel):
        inner: Inner
        items: list[Inner] = []

    raw = to_provider_schema(Outer)
    strict = to_strict_schema(raw)
    assert strict["required"] == ["inner", "items"]
    assert strict["$defs"]["Inner"]["required"] == ["a"]
    assert strict["$defs"]["Inner"]["additionalProperties"] is False
    assert "required" not in raw["$defs"]["Inner"]


def _objects(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if "properties" in node or node.get("type") == "object":
            found.append(node)
        for value in node.values():
            found.extend(_objects(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_objects(item))
    return found


def test_sidewall_schema_is_strict_compatible_everywhere() -> None:
    from rodi.tyre.vlm_schema import SidewallRead

    strict = to_strict_schema(SidewallRead.model_json_schema())
    objects = _objects(strict)
    assert objects
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert obj["required"] == list(obj.get("properties", {}))
    text = repr(strict)
    for keyword in ("maxLength", "maxItems", "minimum", "maximum"):
        assert f"'{keyword}'" not in text
