"""One editing turn: a coding agent works on a copy of the manuscript over ACP.

The agent's folder is a draft that holds copies of the manuscript's text files and
nothing else, so whatever it does there reaches the author's files only when the author
keeps the edit. It may read, search and edit inside the draft; every other request, a
shell command or a web fetch above all, is refused. An agent that asks for nothing, such
as Codex in its own sandbox, is held by that sandbox and by the draft.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from panreview.sdk import GatewayUnavailable, KernelContext, open_session

__all__ = ["AgentRunner", "TurnResult"]

EventCallback = Callable[[dict[str, Any]], Awaitable[None]]

TURN_S = 1800
_FLUSH_S = 0.5
_FLUSH_CHARS = 800
_WORDS = {"agent_message_chunk": "said", "agent_thought_chunk": "thought"}
_PATH_KEYS = ("file_path", "path", "fileName", "notebook_path")
_FACTS = ("title", "kind", "status", "locations", "content", "rawInput")
# Stop reasons that leave a finished turn, with what the author should know about each.
_FINISHED = {
    "end_turn": "completed", "max_tokens": "cut short by the model's output limit",
    "max_turn_requests": "stopped at the agent's step limit",
}  # fmt: skip


@dataclass(frozen=True)
class TurnResult:
    outcome: str


def _paths(call: Mapping[str, Any]) -> list[str]:
    """Every path a tool call names, in its locations, its diffs or its arguments."""
    found = [x.get("path") for x in call.get("locations") or [] if isinstance(x, dict)]
    found += [x.get("path") for x in call.get("content") or [] if isinstance(x, dict)]
    raw = call.get("rawInput")
    if isinstance(raw, dict):
        found += [raw.get(key) for key in _PATH_KEYS]
    return list(dict.fromkeys(p for p in found if isinstance(p, str) and p))


class _Watch:
    """What the agent reports, as the turn's own events, and what it may do."""

    def __init__(self, draft: Path, put: Callable[[dict[str, Any]], None]) -> None:
        self.draft, self._put = draft.resolve(), put
        self._calls: dict[str, dict[str, Any]] = {}
        self.refused = 0

    def _inside(self, path: str) -> str | None:
        """``path`` relative to the draft, or None when it leads out of it."""
        full = (self.draft / path).resolve()
        return str(full.relative_to(self.draft)) if full.is_relative_to(self.draft) else None

    def _merged(self, body: Mapping[str, Any]) -> dict[str, Any]:
        call = self._calls.setdefault(str(body.get("toolCallId")), {})
        call.update({k: body[k] for k in _FACTS if body.get(k)})
        return call

    def update(self, body: dict[str, Any]) -> None:
        kind = str(body.get("sessionUpdate"))
        if kind in _WORDS:
            text = (body.get("content") or {}).get("text")
            if text:
                self._put({"type": _WORDS[kind], "text": text})
        elif kind in ("tool_call", "tool_call_update"):
            call = self._merged(body)
            self._put({
                "type": "tool", "id": str(body.get("toolCallId")),
                "kind": call.get("kind") or "other", "title": str(call.get("title") or "")[:300],
                "paths": [self._inside(p) or p for p in _paths(call)],
                "status": call.get("status") or "pending",
            })  # fmt: skip

    def permission(self, body: dict[str, Any]) -> str | None:
        call = self._merged(body.get("toolCall") or {})
        kind, paths = call.get("kind"), _paths(call)
        allowed = all(self._inside(p) is not None for p in paths) and (
            (kind in ("read", "edit") and bool(paths)) or kind == "search"
        )
        offered = {o.get("kind"): o.get("optionId") for o in body.get("options") or []}
        if allowed:
            return offered.get("allow_once") or offered.get("allow_always")
        self.refused += 1
        self._put({"type": "refused", "title": str(call.get("title") or kind or "a request")[:300]})
        return offered.get("reject_once") or offered.get("reject_always")


async def _relay(queue: asyncio.Queue[dict[str, Any] | None], on_event: EventCallback) -> None:
    """Pass events on in order until None, joining streamed words into passages."""
    held: dict[str, Any] | None = None
    while True:
        try:
            async with asyncio.timeout(_FLUSH_S if held else None):
                item = await queue.get()
        except TimeoutError:
            item = {"type": "pause"}
        if held and item and item["type"] == held["type"] and len(held["text"]) < _FLUSH_CHARS:
            held["text"] += item["text"]
            continue
        if held:
            await on_event(held)
            held = None
        if item is None:
            return
        if "text" in item:
            held = item
        elif item["type"] != "pause":
            await on_event(item)


class AgentRunner:
    def __init__(self, ctx: KernelContext) -> None:
        self._ctx = ctx

    async def run_turn(
        self, draft: Path, task: str, *, route: str, resume: str | None,
        on_event: EventCallback, on_session: Callable[[str], Awaitable[None]],
    ) -> TurnResult:  # fmt: skip
        """Run ``task`` with the agent and model of ``route`` in ``draft``."""
        agent, model = self._ctx.models.agent(route)
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        watch = _Watch(draft, queue.put_nowait)
        relay = asyncio.create_task(_relay(queue, on_event))
        try:
            async with open_session(
                agent, agent.launch(agent.edit), draft, resume=resume,
                on_update=watch.update, on_permission=watch.permission,
            ) as session:  # fmt: skip
                await session.choose_model(model)
                await on_session(session.id)
                async with asyncio.timeout(TURN_S):
                    body = await session.prompt([{"type": "text", "text": task}])
        finally:
            queue.put_nowait(None)
            await relay
        reason = str(body.get("stopReason") or "end_turn")
        if reason == "cancelled" and watch.refused:
            return TurnResult("ended when a request was refused")  # as Codex does
        if reason not in _FINISHED:
            raise GatewayUnavailable(f"{agent.name} stopped without finishing: {reason}")
        return TurnResult(_FINISHED[reason])
