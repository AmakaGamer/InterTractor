"""Provider-neutral vision-model interface (D-002). Every model call in the repo goes through here.

v0: the interface and a ``FakeLLMClient`` for tests. Real Gemini/OpenAI clients (structured output, disk
cache, retries, timeouts) are added behind the same interface; see .claude/rules/llm-client.md.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from pydantic import BaseModel

from rodi.errors import ExternalServiceError

T = TypeVar("T", bound=BaseModel)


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


def get_llm_client() -> VisionLLM:
    """Client for the provider in RODI_VLM_PROVIDER. Real providers are not wired yet (Workstream A, M1)."""
    raise ExternalServiceError("No real vision provider configured yet; use FakeLLMClient or mocks")
