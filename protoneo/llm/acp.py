"""One session with a coding agent over the Agent Client Protocol (ACP).

``open_session`` starts the agent in its own process group, opens a session and
closes both when the block ends, whatever happened inside. The transport is the
official SDK's connection; messages stay plain dicts, because each agent sends
updates of its own that a closed schema would reject.

ProtoNeo offers an agent no file or terminal access of its own. A permission
request goes to ``on_permission``, which answers with an option id or refuses.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from acp.connection import Connection
from acp.exceptions import RequestError

from protoneo import __version__
from protoneo.core.errors import GatewayUnavailable, LoginRequired
from protoneo.llm.agents import Agent, Launch
from protoneo.llm.errors import sanitize_error_message

__all__ = ["AcpSession", "Choice", "Permission", "Update", "open_session", "refuse"]

Update = Callable[[dict[str, Any]], None]
"""Receives each ``session/update`` body in order. Must not block."""
Permission = Callable[[dict[str, Any]], str | None]
"""Answers a ``session/request_permission`` with an option id, or None to refuse."""

CONNECT_S = 90.0
"""Covers a first start through npx, which downloads the adapter."""
_LINE_LIMIT = 32 * 1024 * 1024
_STDERR_TAIL = 2000
_AUTH_REQUIRED = -32000


@dataclass(frozen=True)
class Choice:
    """One select option of a session: its id, what is chosen and what can be."""

    id: str
    current: str
    values: dict[str, str]
    """Value to display name, in the agent's order."""


def _choices(options: object, category: str) -> Choice | None:
    for option in options if isinstance(options, list) else []:
        if not isinstance(option, dict) or option.get("category") != category:
            continue
        values: dict[str, str] = {}
        for entry in option.get("options") or []:
            # A select may list its values in groups.
            for item in entry.get("options") or [entry]:
                if isinstance(item.get("value"), str):
                    values.setdefault(item["value"], str(item.get("name") or item["value"]))
        return Choice(str(option.get("id")), str(option.get("currentValue") or ""), values)
    return None


def refuse(options: Sequence[Mapping[str, Any]]) -> str | None:
    """The option that refuses one request, if the agent offers it."""
    kinds = {o.get("kind"): o.get("optionId") for o in options}
    chosen = kinds.get("reject_once") or kinds.get("reject_always")
    return chosen if isinstance(chosen, str) else None


class AcpSession:
    """An open session. Use it inside ``open_session``."""

    def __init__(self, agent: Agent, connection: Connection, capabilities: dict[str, Any]) -> None:
        self.agent = agent
        self.capabilities = capabilities
        self.id = ""
        self._connection = connection
        self._options: object = None
        self._modes: dict[str, Any] = {}

    @property
    def images(self) -> bool:
        return bool((self.capabilities.get("promptCapabilities") or {}).get("image"))

    @property
    def models(self) -> Choice | None:
        return _choices(self._options, "model")

    @property
    def efforts(self) -> Choice | None:
        return _choices(self._options, "thought_level")

    async def open(self, cwd: Path, meta: Mapping[str, Any], resume: str | None) -> None:
        params: dict[str, Any] = {"cwd": str(cwd), "mcpServers": []}
        if meta:
            params["_meta"] = dict(meta)
        sessions = self.capabilities.get("sessionCapabilities") or {}
        if resume and "resume" in sessions:
            body = await self._ask("session/resume", {**params, "sessionId": resume})
        elif resume and self.capabilities.get("loadSession"):
            body = await self._ask("session/load", {**params, "sessionId": resume})
        else:
            resume = None
            body = await self._ask("session/new", params)
        self.id = resume or str(body.get("sessionId") or "")
        if not self.id:
            raise GatewayUnavailable(f"{self.agent.name} opened no session")
        self._options, self._modes = body.get("configOptions"), body.get("modes") or {}

    async def choose_model(self, model: str) -> None:
        """Select ``model`` and check that the agent confirms it (rule 11)."""
        offered = self.models
        if offered is None:
            raise GatewayUnavailable(f"{self.agent.name} offers no choice of model")
        if model not in offered.values:
            names = ", ".join(offered.values)
            raise GatewayUnavailable(f"{self.agent.name} has no model {model!r}; it has {names}")
        await self._choose(offered, model)
        now = self.models
        if now is None or now.current != model:
            raise GatewayUnavailable(
                f"{self.agent.name} did not switch to {model!r} "
                f"(it reports {now.current if now else 'nothing'!r})"
            )

    async def choose_effort(self, effort: str | None) -> None:
        """Ask for ``effort`` where the model has it; its own default stands otherwise."""
        offered = self.efforts
        if effort is not None and offered is not None and effort in offered.values:
            await self._choose(offered, effort)

    async def choose_mode(self, wanted: Sequence[str]) -> str | None:
        """Enter the first of ``wanted`` the agent has. Returns the mode, or None if it has none.

        Mode ids can be URIs whose fragment is the name.
        """
        option = _choices(self._options, "mode")
        have = [str(m.get("id")) for m in self._modes.get("availableModes") or []]
        have = have or (list(option.values) if option else [])
        by_name = {mode.rsplit("#", 1)[-1]: mode for mode in have}
        mode = next((by_name[name] for name in wanted if name in by_name), None)
        if mode is None:
            return None
        if self._modes:
            await self._ask("session/set_mode", {"sessionId": self.id, "modeId": mode})
        elif option is not None:
            await self._choose(option, mode)
        return mode

    async def prompt(self, blocks: list[dict[str, Any]]) -> dict[str, Any]:
        return await self._ask("session/prompt", {"sessionId": self.id, "prompt": blocks})

    async def cancel(self) -> None:
        with contextlib.suppress(ConnectionError, RuntimeError):
            await self._connection.send_notification("session/cancel", {"sessionId": self.id})

    async def _choose(self, option: Choice, value: str) -> None:
        if option.current == value:
            return
        body = await self._ask("session/set_config_option", {
            "sessionId": self.id, "configId": option.id, "value": value,
        })  # fmt: skip
        self._options = body.get("configOptions") or self._options

    async def _ask(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        body = await self._connection.send_request(method, params)
        return body if isinstance(body, dict) else {}


def _failure(agent: Agent, exc: RequestError) -> Exception:
    if exc.code == _AUTH_REQUIRED:
        return LoginRequired(f"{agent.name} is not signed in. Run `{agent.sign_in}`, then retry.")
    data = exc.data if isinstance(exc.data, dict) else {"details": exc.data}
    detail = data.get("details") or data.get("message") or ""
    said = f"{exc}: {detail}" if detail and str(detail) not in str(exc) else str(exc)
    return GatewayUnavailable(f"{agent.name} failed: {sanitize_error_message(said)[:500]}")


async def _stop(process: asyncio.subprocess.Process) -> None:
    """End the agent and what it started: SIGTERM to its group, SIGKILL after 3 s."""
    for sig, wait in ((signal.SIGTERM, 3.0), (signal.SIGKILL, 3.0)):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            if os.name == "posix":
                os.killpg(process.pid, sig)
            else:
                process.terminate()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), wait)
            return


async def _tail(stream: asyncio.StreamReader, into: bytearray) -> None:
    while chunk := await stream.read(4096):
        into.extend(chunk)
        del into[:-_STDERR_TAIL]


@asynccontextmanager
async def open_session(
    agent: Agent,
    launch: Launch,
    cwd: Path,
    *,
    on_update: Update,
    on_permission: Permission,
    meta: Mapping[str, Any] | None = None,
    resume: str | None = None,
    on_start: Callable[[int], None] | None = None,
) -> AsyncIterator[AcpSession]:
    """Start ``agent`` in ``cwd`` and open a session, or continue ``resume`` if it can.

    Raises ``LoginRequired`` when the agent asks for a sign-in, ``GatewayUnavailable`` when it
    refuses or cannot start, and ``ConnectionError`` when it goes away.
    """
    if why := agent.missing():
        raise GatewayUnavailable(why)
    process = await asyncio.create_subprocess_exec(
        *launch.argv, cwd=cwd, env=launch.env, start_new_session=True, limit=_LINE_LIMIT,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    assert process.stdin and process.stdout and process.stderr
    said = bytearray()
    errors = asyncio.create_task(_tail(process.stderr, said))
    # History replayed by session/load is not news.
    live = False
    streamed: dict[tuple[str, str], list[str]] = {}

    def repeats(update: dict[str, Any]) -> bool:
        """Whether a chunk only says its whole message again, as Claude's adapter ends some."""
        kind, content = str(update.get("sessionUpdate")), update.get("content")
        if not kind.endswith("_chunk") or not isinstance(content, dict):
            return False
        text = str(content.get("text") or "")
        said = streamed.setdefault((kind, str(update.get("messageId"))), [])
        if len(said) > 1 and text == "".join(said):
            return True
        said.append(text)
        return False

    async def handle(method: str, params: Any, is_notification: bool) -> Any:
        body = params if isinstance(params, dict) else {}
        if method == "session/update":
            update = body.get("update") or {}
            if live and not repeats(update):
                on_update(update)
            return None
        if method == "session/request_permission":
            chosen = on_permission(body)
            if chosen is None:
                return {"outcome": {"outcome": "cancelled"}}
            return {"outcome": {"outcome": "selected", "optionId": chosen}}
        if is_notification:
            return None
        raise RequestError.method_not_found(method)

    connection = Connection(handle, process.stdin, process.stdout)
    try:
        if on_start is not None:
            on_start(process.pid)
        async with asyncio.timeout(CONNECT_S):
            hello = await connection.send_request("initialize", {
                "protocolVersion": 1,
                "clientInfo": {"name": "protoneo", "title": "ProtoNeo", "version": __version__},
                "clientCapabilities": {
                    "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False,
                },
            })  # fmt: skip
            session = AcpSession(agent, connection, (hello or {}).get("agentCapabilities") or {})
            await session.open(cwd, {**launch.setup.meta, **(meta or {})}, resume)
            await session.choose_mode(launch.setup.modes)
        live = True
        try:
            yield session
        except asyncio.CancelledError:
            await session.cancel()
            raise
    except RequestError as exc:
        raise _failure(agent, exc) from exc
    except TimeoutError as exc:
        raise ConnectionError(f"{agent.name} did not answer in time") from exc
    except ConnectionError as exc:
        tail = sanitize_error_message(said.decode(errors="replace").strip())[-400:]
        raise ConnectionError(f"{agent.name} stopped" + (f": {tail}" if tail else "")) from exc
    finally:
        with contextlib.suppress(ConnectionError):
            await connection.close()
        await asyncio.shield(_stop(process))
        errors.cancel()
