"""The LLM gateway contract.

Everything above the llm layer talks to models through ``LLMGateway``. The
LiteLLM adapter, the caching wrapper and ``ScriptedLLM`` in
``panreview.llm.testing`` all implement it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, runtime_checkable

from panreview.llm.types import LLMRequest, LLMResult, ModelInfo

__all__ = ["LLMGateway", "TokenCallback"]

TokenCallback = Callable[[str], None]
"""Receives each streamed content chunk in order."""


@runtime_checkable
class LLMGateway(Protocol):
    async def generate(
        self, req: LLMRequest, *, on_token: TokenCallback | None = None
    ) -> LLMResult: ...

    def capabilities(self, model: str) -> ModelInfo: ...
