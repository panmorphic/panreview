"""What models are, and the requests and results every gateway speaks."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer

from protoneo.core.spec import InferenceParams

Locality = Literal["local", "lan", "cloud"]


class ModelCapability(StrEnum):
    VISION = "vision"
    STRUCTURED_OUTPUT = "structured_output"
    FUNCTION_CALLING = "function_calling"
    STREAMING = "streaming"
    EXTENDED_THINKING = "extended_thinking"
    REASONING_CONTROL = "reasoning_control"


class ModelTier(StrEnum):
    """Who runs the model and how it is paid for."""

    LOCAL = "local"
    CLOUD_API = "cloud_api"
    SUBSCRIPTION = "subscription"


class ModelInfo(BaseModel):
    """What is known of a model: where it runs, how much it reads and what it can do."""

    model_id: str
    provider: str
    capabilities: set[ModelCapability] = Field(default_factory=set)
    max_context: int = 0
    tier: ModelTier = ModelTier.LOCAL
    display_name: str = ""
    family: str = "other"
    """Model family, for panel diversity."""
    locality: Locality = "cloud"

    @property
    def tool_calling(self) -> bool:
        return ModelCapability.FUNCTION_CALLING in self.capabilities

    @property
    def json_schema(self) -> bool:
        return ModelCapability.STRUCTURED_OUTPUT in self.capabilities

    @property
    def vision(self) -> bool:
        return ModelCapability.VISION in self.capabilities

    @property
    def context_window(self) -> int:
        return self.max_context


class TokenUsage(BaseModel):
    """Token counts from a single LLM call."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    cost: float = 0.0


# Gateway contract (architecture section 13)


class _Wire(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ToolDef(_Wire):
    """The wire-level tool schema sent to a model. ``protoneo.tools`` converts to it."""

    name: str
    description: str = ""
    parameters: dict[str, Any] = Field(default_factory=dict)


class ToolCall(_Wire):
    """A native tool call emitted by a model (rule 12)."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(_Wire):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    images: list[str] = Field(default_factory=list)
    """Data URLs sent after ``content``. Part of the cache key when present."""

    @model_serializer(mode="wrap")
    def _without_empty_images(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # A message with no images serializes as it always did, so every recorded
        # request and cassette key stays byte-identical.
        data: dict[str, Any] = handler(self)
        if not self.images:
            data.pop("images", None)
        return data


class JsonSchemaFormat(_Wire):
    """A ``response_format`` of type json_schema."""

    name: str
    json_schema: dict[str, Any]
    strict: bool = True


class LLMRequest(_Wire):
    model: str
    messages: list[ChatMessage]
    tools: list[ToolDef] = Field(default_factory=list)
    tool_choice: Literal["auto", "none", "required"] = "auto"
    response_format: JsonSchemaFormat | None = None
    inference: InferenceParams = Field(default_factory=InferenceParams)
    seed: int | None = None
    tags: dict[str, str] = Field(default_factory=dict)


class LLMResult(_Wire):
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    finish_reason: str = "stop"
    usage: TokenUsage = Field(default_factory=TokenUsage)
    model_served: str
    latency_ms: int = 0
    cached: bool = False
