"""The coding agents a seat can run on through the Agent Client Protocol (ACP).

An agent is a program the user installed and signed in to. PanReview starts it,
speaks ACP with it over stdio and reads no credential of it. Four are known by
name; Settings can add any other ACP agent by its command.

A seat is one answer to one prompt, and the prompt carries a document nobody
vetted. So an agent in a seat starts with its tools switched off where it has a
switch for that, in its most restricted mode, in an empty directory. The
session (``panreview.llm.acp``) also refuses every permission request, and the
gateway drops an answer during which any tool ran.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from panreview.llm.types import Locality
from panreview.store.preferences import AgentCommand

__all__ = ["Agent", "Launch", "Setup", "custom_agent", "known_agents"]

_SECRET = re.compile(r"(_API_KEY|_AUTH_TOKEN|_ACCESS_TOKEN|_SECRET|_API_TOKEN)$")


@dataclass(frozen=True)
class Setup:
    """How an agent starts for one kind of work."""

    args: tuple[str, ...] = ()
    env: Callable[[], Mapping[str, str]] = dict
    """Asked at each start, because it can depend on the agent's own settings."""
    meta: Mapping[str, Any] = field(default_factory=dict)
    """``_meta`` of ``session/new``."""
    modes: tuple[str, ...] = ()
    """Session modes to ask for, the most restricted first."""


@dataclass(frozen=True)
class Launch:
    argv: list[str]
    env: dict[str, str]
    setup: Setup


@dataclass(frozen=True)
class Agent:
    id: str
    name: str
    program: str
    """The program the user installs; the agent is offered when it is on ``PATH``."""
    sign_in: str
    """The command that signs in, shown when the agent says it needs that."""
    start: Callable[[], list[str]]
    seat: Setup
    """One answer to one prompt, no tools."""
    edit: Setup
    """Reading and editing the files of one folder, no web."""
    env: Mapping[str, str] = field(default_factory=dict)
    system_prompt: bool = False
    """The agent takes a seat's system prompt as ``_meta.systemPrompt``, not in the prompt."""
    adapter: str | None = None
    """The ACP adapter from npm, for an agent that does not speak ACP itself."""
    locality: Locality = "cloud"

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

    def launch(self, setup: Setup) -> Launch:
        # A key in the environment would replace the sign-in the user chose this agent for.
        env = {k: v for k, v in os.environ.items() if not _SECRET.search(k)}
        return Launch([*self.start(), *setup.args], {**env, **self.env, **setup.env()}, setup)


def _adapter(binary: str, package: str) -> Callable[[], list[str]]:
    """The installed adapter, else npm's copy of the pinned one."""

    def argv() -> list[str]:
        return [binary] if shutil.which(binary) else ["npx", "-y", package]

    return argv


def _which(name: str) -> str:
    return shutil.which(name) or name


def _claude(tools: list[str], *modes: str) -> Setup:
    options = {"tools": tools, "settingSources": [], "strictMcpConfig": True, "mcpServers": {}}
    return Setup(meta={"claudeCode": {"options": options}}, modes=modes)


def _codex(**features: bool) -> Setup:
    """Codex's ``read-only`` mode still writes inside its folder, from a sandbox without
    network; a seat has no tool to do it with."""
    off = dict.fromkeys(("multi_agent", "goals", "hooks", "tool_suggest", "plugins", "apps"), False)

    def env() -> dict[str, str]:
        # Codex merges tables, so an empty one would leave the user's servers running.
        servers = {name: {"enabled": False} for name in _codex_servers()}
        config = {"web_search": "disabled", "mcp_servers": servers, "features": off | features}
        return {"CODEX_CONFIG": json.dumps(config)}

    return Setup(env=env, modes=("read-only",))


def _codex_servers() -> list[str]:
    """The names of the MCP servers in the user's Codex configuration."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        config = tomllib.loads((home / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    servers = config.get("mcp_servers")
    return list(servers) if isinstance(servers, dict) else []


def _copilot(tools: str, mode: str) -> Setup:
    args = (
        f"--available-tools={tools}",
        "--disable-builtin-mcps",
        "--no-custom-instructions",
        "--disallow-temp-dir",
    )
    return Setup(args=args, modes=(mode,))


def known_agents() -> dict[str, Agent]:
    claude_acp = "@agentclientprotocol/claude-agent-acp"
    codex_acp = "@agentclientprotocol/codex-acp"
    plain = ("--include-default-customizations=false",)
    agents = [
        Agent(
            id="claude", name="Claude Code", program="claude", sign_in="claude auth login",
            start=_adapter("claude-agent-acp", f"{claude_acp}@0.107.0"), adapter=claude_acp,
            env={"CLAUDE_CODE_EXECUTABLE": _which("claude"),
                 "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}, system_prompt=True,
            seat=_claude([], "default", "plan"),
            edit=_claude(["Read", "Edit", "Write", "Glob", "Grep"], "default"),
        ),
        Agent(
            id="codex", name="Codex", program="codex", sign_in="codex login",
            start=_adapter("codex-acp", f"{codex_acp}@1.12.0"), adapter=codex_acp,
            env={"CODEX_PATH": _which("codex"), "INITIAL_AGENT_MODE": "read-only",
                 "NO_BROWSER": "1"},
            seat=_codex(shell_tool=False, unified_exec=False, view_image=False), edit=_codex(),
        ),
        Agent(
            id="copilot", name="GitHub Copilot", program="copilot", sign_in="copilot login",
            start=lambda: ["copilot", "--acp", "--no-auto-update", "--no-ask-user"],
            seat=_copilot("", "plan"), edit=_copilot("view,create,edit,grep,glob", "agent"),
        ),
        Agent(
            id="antigravity", name="Antigravity", program="agy", sign_in="agy acp --login",
            start=lambda: ["agy", "acp", "--sandbox"],
            env={"AGY_CLI_DISABLE_AUTO_UPDATE": "true"},
            seat=Setup(args=plain, modes=("plan",)), edit=Setup(args=plain, modes=("default",)),
        ),
    ]  # fmt: skip
    return {agent.id: agent for agent in agents}


def custom_agent(entry: AgentCommand) -> Agent:
    """An ACP agent the user added. Nothing is known of its switches, so a seat asks for a
    ``plan`` or ``read-only`` mode if it has one and relies on the session's refusals."""
    env = {k: os.environ.get(v[1:], "") if v.startswith("$") else v for k, v in entry.env.items()}
    return Agent(
        id=entry.id, name=entry.name, program=entry.command[0], locality=entry.locality,
        sign_in=f"sign in with `{entry.command[0]}`", start=lambda: list(entry.command), env=env,
        seat=Setup(modes=("plan", "read-only")), edit=Setup(modes=("default", "build", "agent")),
    )  # fmt: skip
