"""Every model source behind one gateway: servers by address, coding agents over ACP."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from panreview.core.errors import GatewayUnavailable, LoginRequired, ValidationFailed
from panreview.core.spec import InferenceParams
from panreview.llm.access import ModelAccess
from panreview.llm.agents import custom_agent, known_agents
from panreview.llm.gateway_acp import AcpGateway
from panreview.llm.lineup import Lineup
from panreview.llm.lineup_edit import one_model
from panreview.llm.types import ChatMessage, LLMRequest, ModelInfo, ToolDef
from panreview.store.preferences import AgentCommand, Connection, Preferences, PreferencesFile

FAKE = str(Path(__file__).parents[2] / "fixtures" / "fake_agent.py")


def _entry(mode: str = "ok") -> AgentCommand:
    return AgentCommand(
        id="fake", name="Fake", command=[sys.executable, FAKE], env={"FAKE_AGENT": mode}
    )


def _agent(mode: str) -> AcpGateway:
    return AcpGateway(custom_agent(_entry(mode)))


def _ask(model: str = "fake/large", **fields: Any) -> LLMRequest:
    messages = [ChatMessage(role="system", content="Be brief."),
                ChatMessage(role="user", content="Judge this.")]  # fmt: skip
    return LLMRequest(model=model, messages=messages, **fields)


async def test_a_seat_gets_the_chosen_model_no_mode_that_acts_and_no_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SOME_API_KEY", "sk-1")
    tokens: list[str] = []
    agent = _agent("ok")
    result = await agent.generate(
        _ask(inference=InferenceParams(max_tokens=100, reasoning_effort="high")),
        on_token=tokens.append,
    )
    said = json.loads(result.content)
    assert (said["model"], said["effort"], said["mode"]) == ("large", "high", "plan")
    assert said["asked"] == [{"type": "text", "text": "Be brief.\n\nJudge this."}]
    assert said["cwd"] == [] and said["key"] is False
    assert tokens[0].startswith("Warning") and "".join(tokens[1:]) == result.content
    assert agent.capabilities("fake/large").max_context == 64000
    assert result.model_served == "fake/large" and result.usage.total_tokens == 37


async def test_a_permission_request_is_refused() -> None:
    result = await _agent("asks").generate(_ask())
    assert json.loads(result.content)["answer"] == "no"


@pytest.mark.parametrize(
    ("mode", "model", "error", "said"),
    [
        ("tool", "large", GatewayUnavailable, r"used a tool \(Read /etc/passwd\)"),
        ("signed_out", "large", LoginRequired, "not signed in"),
        ("stubborn", "large", GatewayUnavailable, "did not switch to 'large'"),
        ("ok", "huge", GatewayUnavailable, "has no model 'huge'"),
        ("dies", "large", ConnectionError, "Fake stopped: out of memory"),
    ],
)
async def test_an_answer_that_cannot_be_trusted_is_an_error(
    mode: str, model: str, error: type[Exception], said: str
) -> None:
    with pytest.raises(error, match=said):
        await _agent(mode).generate(_ask(f"fake/{model}"))


async def test_a_request_with_tools_never_starts_the_agent() -> None:
    tool = ToolDef(name="look", description="", parameters={"type": "object"})
    with pytest.raises(ValidationFailed, match="no native tool calling"):
        await _agent("dies").generate(_ask(tools=[tool]))


async def test_checking_an_agent_lists_its_models_or_says_why_not() -> None:
    state = await _agent("ok").check()
    assert state.state == "ready" and state.efforts == ["low", "high"]
    assert state.models == {"small": "Small", "large": "Large"}  # "auto" names no model
    assert (await _agent("signed_out").check()).state == "signed_out"
    gone = custom_agent(AgentCommand(id="gone", name="Gone", command=["no-such-program"]))
    assert "not on PATH" in ((await AcpGateway(gone).check()).detail or "")


def test_every_known_agent_starts_a_seat_without_its_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('[mcp_servers.mail]\ncommand = "mail"\n')
    agents = known_agents()
    assert agents["claude"].seat.meta["claudeCode"]["options"]["tools"] == []
    codex = json.loads(agents["codex"].seat.env()["CODEX_CONFIG"])
    assert codex["features"]["shell_tool"] is False and codex["web_search"] == "disabled"
    assert codex["mcp_servers"] == {"mail": {"enabled": False}}
    assert "--available-tools=" in agents["copilot"].seat.args
    assert "--sandbox" in agents["antigravity"].start()


@pytest.fixture
def no_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable))


async def test_routes_find_their_source_and_settings_apply_at_once(no_environment: None) -> None:
    desk = Connection(id="desk", name="Desk", url="http://127.0.0.1:9/v1", api_key="k1")
    models = ModelAccess(Preferences())
    assert models.health(None).state == "unset"
    models.apply(Preferences(connections=[desk], agents=[_entry()]))
    server = models.servers["desk"]
    server.gateway.declare({"m": ModelInfo(model_id="m", provider="x", locality="local")})
    assert models.capabilities("desk/m").model_id == "desk/m"

    # An unchanged server keeps what it told; a new key is a new server.
    models.apply(Preferences(connections=[desk.model_copy(update={"name": "Desk 2"})]))
    assert models.servers["desk"] is server and server.name == "Desk 2"
    models.apply(Preferences(connections=[desk.model_copy(update={"api_key": "k2"})]))
    assert models.servers["desk"] is not server
    models.apply(Preferences())
    with pytest.raises(GatewayUnavailable, match="add one in Settings"):
        await models.generate(_ask("desk/m"))


async def test_one_agent_model_fills_every_seat(no_environment: None) -> None:
    models = ModelAccess(Preferences(agents=[_entry()]))
    await models.check(agents=True)
    choice = next(c for c in models.choices() if c.route == "fake/large")
    assert (choice.kind, choice.locality, choice.thinking) == ("agent", "cloud", True)
    right, wrong = (
        Lineup.model_validate(one_model("solo", route, models.capabilities(route)))
        for route in ("fake/large", "fake/huge")
    )
    assert models.problems(right) == [] and models.health(right).state == "ok"
    assert "has no model 'fake/huge'" in models.problems(wrong)[0]
    assert json.loads((await models.generate(_ask())).content)["model"] == "large"


def test_the_settings_file_is_private_and_never_reset(tmp_path: Path) -> None:
    file = PreferencesFile(tmp_path)
    desk = Connection(id="desk", name="Desk", url="http://127.0.0.1:9/v1/", api_key="k1")
    file.change(lambda p: p.model_copy(update={"connections": [desk]}))
    assert file.path.stat().st_mode & 0o777 == 0o600
    assert PreferencesFile(tmp_path).get().connections[0].url == "http://127.0.0.1:9/v1"
    with pytest.raises(ValidationFailed, match="not valid"):
        file.change(lambda p: p.model_copy(update={"connections": [desk, desk]}))
    before = file.path.read_text()
    file.path.write_text('{"endpoints": []}')
    with pytest.raises(ValidationFailed, match="not valid"):
        PreferencesFile(tmp_path).get()
    file.path.write_text(before)
    with pytest.raises(ValueError, match="built-in name"):
        Connection(id="claude", name="x", url="http://127.0.0.1")
