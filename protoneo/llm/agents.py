"""The coding agents a seat can run on through the Agent Client Protocol (ACP).

An agent is a program the user installed and signed in to. ProtoNeo starts it,
speaks ACP with it over stdio and reads no credential of it. Four are known by
name; Settings can add any other ACP agent by its command.

A seat is one answer to one prompt, and the prompt carries a document nobody
vetted. So an agent in a seat starts with its tools switched off where it has a
switch for that, in its most restricted mode, in an empty directory. The
session (``protoneo.llm.acp``) also refuses every permission request, and the
gateway drops an answer during which any tool ran.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from protoneo.store.preferences import AgentCommand

__all__ = ["Agent", "Launch", "custom_agent", "known_agents"]

_SECRET = re.compile(r"(_API_KEY|_AUTH_TOKEN|_ACCESS_TOKEN|_SECRET|_API_TOKEN)$")


@dataclass(frozen=True)
class Launch:
    """How one session of an agent starts."""

    argv: list[str]
    env: dict[str, str]
    session_meta: dict[str, Any] = field(default_factory=dict)
    """``_meta`` of ``session/new``."""
    system_prompt: bool = False
    """The agent takes the system prompt as ``_meta.systemPrompt`` instead of in the prompt."""


@dataclass(frozen=True)
class Agent:
    id: str
    name: str
    program: str
    """The program the user installs; the agent is offered when it is on ``PATH``."""
    sign_in: str
    """The command that signs in, shown when the agent says it needs that."""
    start: Callable[[], list[str]]
    seat_args: tuple[str, ...] = ()
    seat_env: Mapping[str, str] = field(default_factory=dict)
    seat_meta: Mapping[str, Any] = field(default_factory=dict)
    seat_modes: tuple[str, ...] = ()
    """Session modes to ask for in a seat, most restricted first."""
    edit_modes: tuple[str, ...] = ()
    """Session modes to ask for when the agent edits files and asks before it does."""
    env: Mapping[str, str] = field(default_factory=dict)
    system_prompt: bool = False
    adapter: str | None = None
    """The ACP adapter from npm, for an agent that does not speak ACP itself."""

    @property
    def prefix(self) -> str:
        return f"{self.id}/"

    def missing(self) -> str | None:
        """Why the agent cannot start here, or None."""
        if shutil.which(self.program) is None:
            return f"{self.name} is not installed: `{self.program}` is not on PATH"
        if shutil.which(self.start()[0]) is None:
            return f"{self.name} needs its ACP adapter: run `npm install -g {self.adapter}`"
        return None

    def launch(self, *, seat: bool) -> Launch:
        # A key in the environment would replace the sign-in the user chose this agent for.
        env = {k: v for k, v in os.environ.items() if not _SECRET.search(k)}
        env.update(self.env)
        if seat:
            env.update(self.seat_env)
        return Launch(
            argv=[*self.start(), *(self.seat_args if seat else ())], env=env,
            session_meta=dict(self.seat_meta) if seat else {},
            system_prompt=self.system_prompt and seat,
        )  # fmt: skip


def _adapter(binary: str, package: str) -> Callable[[], list[str]]:
    """The installed adapter, else npm's copy of the pinned one."""

    def argv() -> list[str]:
        return [binary] if shutil.which(binary) else ["npx", "-y", package]

    return argv


def _which(name: str) -> str:
    return shutil.which(name) or name


def known_agents() -> dict[str, Agent]:
    claude_acp = "@agentclientprotocol/claude-agent-acp"
    codex_acp = "@agentclientprotocol/codex-acp"
    agents = [
        Agent(
            id="claude", name="Claude Code", program="claude", sign_in="claude auth login",
            start=_adapter("claude-agent-acp", f"{claude_acp}@0.107.0"), adapter=claude_acp,
            env={"CLAUDE_CODE_EXECUTABLE": _which("claude")},
            seat_meta={"claudeCode": {"options": {
                "tools": [], "settingSources": [], "strictMcpConfig": True, "mcpServers": {},
            }}},
            seat_modes=("default", "plan"), edit_modes=("default",), system_prompt=True,
        ),
        Agent(
            id="codex", name="Codex", program="codex", sign_in="codex login",
            start=_adapter("codex-acp", f"{codex_acp}@1.12.0"), adapter=codex_acp,
            env={"CODEX_PATH": _which("codex"), "INITIAL_AGENT_MODE": "read-only",
                 "NO_BROWSER": "1"},
            seat_env={"CODEX_CONFIG": json.dumps({
                "web_search": "disabled", "mcp_servers": {},
                "features": {"shell_tool": False, "unified_exec": False, "view_image": False,
                             "multi_agent": False, "goals": False, "hooks": False,
                             "tool_suggest": False},
            })},
            seat_modes=("read-only",), edit_modes=("read-only",),
        ),
        Agent(
            id="copilot", name="GitHub Copilot", program="copilot", sign_in="copilot login",
            start=lambda: ["copilot", "--acp", "--no-auto-update", "--no-ask-user"],
            seat_args=("--available-tools=", "--disable-builtin-mcps", "--no-custom-instructions"),
            seat_modes=("plan",), edit_modes=("agent",),
        ),
        Agent(
            id="antigravity", name="Antigravity", program="agy", sign_in="agy acp --login",
            start=lambda: ["agy", "acp", "--sandbox"],
            env={"AGY_CLI_DISABLE_AUTO_UPDATE": "true"},
            seat_args=("--include-default-customizations=false",),
            seat_modes=("plan",), edit_modes=("default",),
        ),
    ]  # fmt: skip
    return {agent.id: agent for agent in agents}


def custom_agent(entry: AgentCommand) -> Agent:
    """An ACP agent the user added. Nothing is known of its switches, so a seat asks for a
    ``plan`` or ``read-only`` mode if it has one and relies on the session's refusals."""
    env = {k: os.environ.get(v[1:], "") if v.startswith("$") else v for k, v in entry.env.items()}
    return Agent(
        id=entry.id, name=entry.name, program=entry.command[0],
        sign_in=f"sign in with `{entry.command[0]}`", start=lambda: list(entry.command), env=env,
        seat_modes=("plan", "read-only"), edit_modes=("default", "build", "agent"),
    )  # fmt: skip
