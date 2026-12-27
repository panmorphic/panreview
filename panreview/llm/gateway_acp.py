"""A seat on a coding agent: one prompt in, one answer out, no tools (``<agent>/<model>``).

Every call opens its own session in an empty directory, so nothing carries over
between seats. The agent reads a document nobody vetted, so three things hold
whatever that document says: tools are switched off where the agent has a switch
(``panreview.llm.agents``), every permission request is refused, and an answer
during which a tool ran anyway is dropped. The last one is what keeps a file the
agent might have opened out of the answer.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from panreview.core.errors import (
    GatewayUnavailable,
    LoginRequired,
    PanReviewError,
    ValidationFailed,
)
from panreview.llm.acp import AcpSession, open_session, refuse
from panreview.llm.agents import Agent
from panreview.llm.gateway import TokenCallback
from panreview.llm.model_identity import model_family
from panreview.llm.types import (
    LLMRequest,
    LLMResult,
    ModelCapability,
    ModelInfo,
    ModelTier,
    TokenUsage,
)

__all__ = ["AcpGateway", "AgentState"]

log = logging.getLogger(__name__)

TIMEOUT_S = 900.0
SESSIONS = 4
"""Sessions of one agent at a time; each is a process of a few hundred megabytes."""
DEFAULT_CONTEXT = 200_000
_VAGUE = frozenset({"default", "auto"})
"""Choices that leave the model to the agent. An answer names the model that gave it."""
_OFF = frozenset({"", "none", "off"})


class AgentState(BaseModel):
    """What asking an agent told. ``unchecked`` until someone asks: asking starts it."""

    state: Literal["ready", "signed_out", "missing", "failed", "unchecked"]
    detail: str | None = None
    models: dict[str, str] = {}
    """Model to its display name."""
    efforts: list[str] = []


def _split(req: LLMRequest) -> tuple[str, list[dict[str, Any]]]:
    """The system prompt and the content blocks of the one user prompt."""
    if req.tools:
        raise ValidationFailed(f"{req.model} has no native tool calling; use pack mode")
    system = "\n\n".join(m.content for m in req.messages if m.role == "system")
    rest = [m for m in req.messages if m.role != "system"]
    if any(m.role == "tool" or m.tool_calls for m in rest):
        raise ValidationFailed(f"{req.model} cannot replay a tool transcript")
    if not rest or rest[-1].role != "user":
        raise ValidationFailed(f"a request to {req.model} must end with a user message")
    text = rest[-1].content
    if len(rest) > 1:
        history = "\n".join(f"<{m.role}>\n{m.content}\n</{m.role}>" for m in rest[:-1])
        text = f"<conversation-history>\n{history}\n</conversation-history>\n\n{text}"
    images = [_image(url) for m in rest for url in m.images]
    return system, [{"type": "text", "text": text}, *images]


def _image(url: str) -> dict[str, Any]:
    head, _, data = url.partition(",")
    if not head.startswith("data:") or not head.endswith(";base64"):
        raise ValidationFailed("an agent takes images only as base64 data URLs")
    base64.b64decode(data, validate=True)
    return {"type": "image", "mimeType": head[5:-7], "data": data}


class _Answer:
    """Collects what one prompt streams."""

    def __init__(self, on_token: TokenCallback | None) -> None:
        self.on_token = on_token
        self.messages: dict[str, list[str]] = {}
        self.window = 0
        self.tool: str | None = None
        self.stopped = asyncio.Event()

    def update(self, body: dict[str, Any]) -> None:
        kind = body.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = body.get("content") or {}
            text = content.get("text") if content.get("type") == "text" else None
            if text:
                self.messages.setdefault(str(body.get("messageId") or ""), []).append(text)
                if self.on_token is not None:
                    self.on_token(text)
        elif kind == "usage_update":
            self.window = int(body.get("size") or 0)
        elif kind == "tool_call" and self.tool is None:
            self.tool = str(body.get("title") or body.get("kind") or "a tool")
            self.stopped.set()

    @property
    def text(self) -> str:
        """The answer. An agent that names its messages sends its own warnings without a name."""
        named = {k: v for k, v in self.messages.items() if k}
        return "".join("".join(said) for said in (named or self.messages).values())

    def permission(self, body: dict[str, Any]) -> str | None:
        return refuse(body.get("options") or [])


def _usage(body: Mapping[str, Any]) -> TokenUsage:
    raw = body.get("usage") or {}

    def count(*keys: str) -> int:
        return sum(int(raw.get(k) or 0) for k in keys)

    prompt = count("inputTokens", "cachedReadTokens", "cachedWriteTokens")
    completion = count("outputTokens")
    return TokenUsage(
        prompt_tokens=prompt, completion_tokens=completion, reasoning_tokens=count("thoughtTokens"),
        total_tokens=prompt + completion,
    )  # fmt: skip


class AcpGateway:
    """An ``LLMGateway`` for one agent's routes, over the sign-in the agent itself holds."""

    def __init__(
        self, agent: Agent, *, declared: Mapping[str, ModelInfo] | None = None,
        timeout_s: float = TIMEOUT_S,
    ) -> None:  # fmt: skip
        self.agent = agent
        self.timeout_s = timeout_s
        self._declared = dict(declared or {})
        self._sessions = asyncio.Semaphore(SESSIONS)
        self._asked: AgentState | None = None
        self._images = False
        self._windows: dict[str, int] = {}
        """Context size by route, as the agent reported it during a call."""
        self._asking = asyncio.Lock()

    def declare(self, model_info: Mapping[str, ModelInfo]) -> None:
        self._declared.update(model_info)

    @property
    def state(self) -> AgentState:
        """The last answer, without starting the agent."""
        if why := self.agent.missing():
            return AgentState(state="missing", detail=why)
        return self._asked or AgentState(state="unchecked")

    async def check(self) -> AgentState:
        """Start the agent, open a session and read its models. No model is called."""
        if self.agent.missing():
            return self.state
        async with self._asking:
            try:
                with tempfile.TemporaryDirectory(prefix="panreview-agent-") as cwd:
                    async with open_session(
                        self.agent, self.agent.launch(self.agent.seat), Path(cwd),
                        on_update=lambda _: None, on_permission=lambda _: None,
                    ) as session:  # fmt: skip
                        self._asked = self._read(session)
            except LoginRequired as exc:
                self._asked = AgentState(state="signed_out", detail=exc.detail)
            except PanReviewError as exc:
                self._asked = AgentState(state="failed", detail=exc.detail)
            except OSError as exc:
                self._asked = AgentState(state="failed", detail=str(exc))
        return self.state

    def _read(self, session: AcpSession) -> AgentState:
        self._images = session.images
        models, efforts = session.models, session.efforts
        return AgentState(
            state="ready",
            models={k: v for k, v in models.values.items() if k not in _VAGUE} if models else {},
            efforts=[e for e in efforts.values if e not in _VAGUE] if efforts else [],
        )

    def capabilities(self, model: str) -> ModelInfo:
        bare = model.removeprefix(self.agent.prefix)
        declared = self._declared.get(model)
        window = self._windows.get(model) or (declared.max_context if declared else 0)
        named = self.state.models.get(bare)
        capabilities = {ModelCapability.STREAMING, ModelCapability.REASONING_CONTROL}
        if self._images:
            capabilities.add(ModelCapability.VISION)
        return ModelInfo(
            model_id=model, provider=self.agent.id, family=model_family(bare),
            capabilities=capabilities,
            max_context=window or DEFAULT_CONTEXT,
            display_name=named or bare, locality=self.agent.locality, tier=ModelTier.SUBSCRIPTION,
        )  # fmt: skip

    async def generate(
        self, req: LLMRequest, *, on_token: TokenCallback | None = None
    ) -> LLMResult:
        system, blocks = _split(req)
        meta = {"systemPrompt": system} if system and self.agent.system_prompt else {}
        if system and not meta:
            blocks[0]["text"] = f"{system}\n\n{blocks[0]['text']}"
        effort = (req.inference.reasoning_effort or "").strip().lower()
        answer = _Answer(on_token)
        started = time.monotonic()
        async with self._sessions:
            with tempfile.TemporaryDirectory(prefix="panreview-agent-") as cwd:
                async with open_session(
                    self.agent, self.agent.launch(self.agent.seat), Path(cwd), meta=meta,
                    on_update=answer.update, on_permission=answer.permission,
                ) as session:  # fmt: skip
                    await session.choose_model(req.model.removeprefix(self.agent.prefix))
                    await session.choose_effort("low" if effort in _OFF else effort)
                    body = await self._prompt(session, blocks, answer)
        reason = str(body.get("stopReason") or "end_turn")
        if reason not in ("end_turn", "max_tokens"):
            raise GatewayUnavailable(f"{self.agent.name} stopped without an answer: {reason}")
        text = answer.text
        if answer.window:
            self._windows[req.model] = answer.window
        if not text.strip():
            raise ConnectionError(f"{self.agent.name} ended its turn without any text")
        return LLMResult(
            content=text, finish_reason="length" if reason == "max_tokens" else "stop",
            usage=_usage(body), model_served=req.model,
            latency_ms=int((time.monotonic() - started) * 1000),
        )  # fmt: skip

    async def _prompt(
        self, session: AcpSession, blocks: list[dict[str, Any]], answer: _Answer
    ) -> dict[str, Any]:
        """The prompt's result. Ends early, with an error, when the agent starts a tool."""
        prompt = asyncio.create_task(session.prompt(blocks))
        tool = asyncio.create_task(answer.stopped.wait())
        try:
            async with asyncio.timeout(self.timeout_s):
                await asyncio.wait({prompt, tool}, return_when=asyncio.FIRST_COMPLETED)
                if answer.tool is None:
                    return await prompt
            await session.cancel()
            raise GatewayUnavailable(
                f"{self.agent.name} used a tool ({answer.tool[:80]}) while answering from the "
                "document alone, so the answer was dropped. Choose another model for this seat."
            )
        finally:
            for task in (prompt, tool):
                task.cancel()
            await asyncio.gather(prompt, tool, return_exceptions=True)
