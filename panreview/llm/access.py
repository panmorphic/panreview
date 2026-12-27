"""Where models come from: one object that runs, Settings and the CLI share.

A route names its place by prefix. ``<server>/<model>`` is a model server from
Settings, ``<agent>/<model>`` a coding agent on this machine, and any other
route goes to the server the environment names (``LLM_BASE_URL``). ``apply``
follows a change in Settings while the server runs, so what Settings shows is
what the next call uses.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from typing import Literal

import httpx
from pydantic import BaseModel

from panreview.core.errors import GatewayUnavailable, ValidationFailed
from panreview.llm.agents import Agent, custom_agent, known_agents
from panreview.llm.errors import sanitize_error_message
from panreview.llm.gateway import LLMGateway, TokenCallback
from panreview.llm.gateway_acp import AcpGateway, AgentState
from panreview.llm.gateway_litellm import LiteLLMGateway
from panreview.llm.lineup import Lineup
from panreview.llm.model_identity import classify_locality, model_family
from panreview.llm.types import (
    LLMRequest,
    LLMResult,
    Locality,
    ModelCapability,
    ModelInfo,
    ModelTier,
)
from panreview.store.preferences import Connection, Preferences

__all__ = [
    "ENVIRONMENT", "LOCAL_SERVERS", "GatewayHealth", "ModelAccess", "ModelChoice", "Server",
    "find_local_servers",
]  # fmt: skip

ENVIRONMENT = "environment"
LOCAL_SERVERS: tuple[tuple[str, str], ...] = (
    ("LM Studio", "http://127.0.0.1:1234/v1"),
    ("Ollama", "http://127.0.0.1:11434/v1"),
    ("llama.cpp", "http://127.0.0.1:8080/v1"),
    ("vLLM", "http://127.0.0.1:8000/v1"),
)
"""Where common model servers listen on this machine."""


class GatewayHealth(BaseModel):
    """Whether the seats of the lineup in use can be filled now."""

    state: Literal["ok", "degraded", "unavailable", "unset"] = "ok"
    """``unset``: no model source is set up at all. ``unavailable``: none of them answers."""
    detail: str | None = None
    errors: list[str] = []


class ModelChoice(BaseModel):
    """A model any seat can take."""

    route: str
    name: str
    source: str
    """The server or agent it comes from, by id."""
    kind: Literal["server", "agent"]
    locality: Locality
    family: str = ""
    context_window: int | None = None
    thinking: bool = False
    """Whether the model reports a reasoning mode, so thinking can be turned on."""


class Server:
    """A model server and what it said last. ``prefix`` is empty for the environment's."""

    def __init__(self, id: str, name: str, gateway: LiteLLMGateway) -> None:
        self.id, self.name, self.gateway = id, name, gateway
        self.prefix = "" if id == ENVIRONMENT else f"{id}/"
        self.error: str | None = None
        self.checked = False

    @property
    def locality(self) -> Locality:
        return classify_locality(self.gateway.api_base)

    @property
    def routes(self) -> list[str]:
        return sorted(self.prefix + model for model in self.gateway.served)

    async def check(self) -> None:
        try:
            await self.gateway.discover()
            self.error = None
        except Exception as exc:  # noqa: BLE001  # whatever it was, the server did not answer
            said = sanitize_error_message(exc) or type(exc).__name__
            self.error = f"{self.gateway.api_base} did not answer: {said}"
        self.checked = True

    def capabilities(self, route: str) -> ModelInfo:
        info = self.gateway.capabilities(route.removeprefix(self.prefix))
        if not self.prefix:
            return info
        # A server that lists only names says nothing of where the model runs; its address does.
        return info.model_copy(update={"model_id": route, "provider": self.id})

    async def generate(self, req: LLMRequest, on_token: TokenCallback | None) -> LLMResult:
        bare = req.model_copy(update={"model": req.model.removeprefix(self.prefix)})
        result = await self.gateway.generate(bare, on_token=on_token)
        return result.model_copy(update={"model_served": self.prefix + result.model_served})

    def declare(self, infos: Mapping[str, ModelInfo]) -> None:
        self.gateway.declare({
            route.removeprefix(self.prefix): info for route, info in infos.items()
            if self.prefix and route.startswith(self.prefix)
        })  # fmt: skip


class ModelAccess:
    """An ``LLMGateway`` over every model source."""

    def __init__(
        self,
        preferences: Preferences,
        lineup: Lineup | None = None,
        *,
        closed: str | None = None,
    ) -> None:
        self.closed = closed
        """Why no call may leave, as under a strict replay. Declared models stay known."""
        self._declared: dict[str, ModelInfo] = lineup.model_infos() if lineup else {}
        self.servers: dict[str, Server] = {}
        self.agents: dict[str, AcpGateway] = {}
        base, key = os.environ.get("LLM_BASE_URL"), os.environ.get("LLM_API_KEY")
        if lineup is not None and os.environ.get(lineup.gateway.base_url_env):
            base, key = lineup.endpoint()
        if base:
            gateway = LiteLLMGateway(base, key, model_info=self._declared)
            self.servers[ENVIRONMENT] = Server(ENVIRONMENT, "From the environment", gateway)
        self.apply(preferences)

    def apply(self, preferences: Preferences) -> None:
        """Follow Settings. A source that did not change keeps what it already told."""
        old = self.servers
        self.servers = {k: v for k, v in old.items() if k == ENVIRONMENT}
        for entry in preferences.connections:
            if entry.enabled:
                self.servers[entry.id] = self._server(entry, old.get(entry.id))
        agents = known_agents()
        agents.update({e.id: custom_agent(e) for e in preferences.agents if e.enabled})
        asked = self.agents
        self.agents = {
            id: asked[id] if id in asked and _starts(asked[id].agent) == _starts(agent)
            else AcpGateway(agent, declared=self._declared)
            for id, agent in agents.items()
        }  # fmt: skip

    def _server(self, entry: Connection, old: Server | None) -> Server:
        fresh = LiteLLMGateway(entry.url, entry.key())
        if old is not None and old.gateway.same_endpoint(fresh):
            old.name = entry.name
            return old
        server = Server(entry.id, entry.name, fresh)
        server.declare(self._declared)
        return server

    def declare(self, model_info: Mapping[str, ModelInfo]) -> None:
        """Add the models another lineup declares; a run on an older route keeps its own."""
        self._declared.update(model_info)
        for server in self.servers.values():
            if server.prefix:
                server.declare(model_info)
            else:
                server.gateway.declare(model_info)
        for agent in self.agents.values():
            agent.declare(model_info)

    # Calls

    def _source(self, route: str) -> Server | AcpGateway | None:
        head = route.split("/", 1)[0] if "/" in route else ""
        return self.servers.get(head) or self.agents.get(head) or self.servers.get(ENVIRONMENT)

    def capabilities(self, model: str) -> ModelInfo:
        source = self._source(model)
        if source is not None:
            return source.capabilities(model)
        return self._declared.get(model) or ModelInfo(
            model_id=model, provider=model.split("/", 1)[0], family=model_family(model),
            locality="cloud", tier=ModelTier.CLOUD_API,
        )  # fmt: skip

    async def generate(
        self, req: LLMRequest, *, on_token: TokenCallback | None = None
    ) -> LLMResult:
        if self.closed is not None:
            raise GatewayUnavailable(self.closed)
        source = self._source(req.model)
        if source is None:
            raise GatewayUnavailable(f"no model source serves {req.model!r}: add one in Settings")
        if isinstance(source, Server):
            return await source.generate(req, on_token)
        return await source.generate(req, on_token=on_token)

    def agent(self, route: str) -> tuple[Agent, str]:
        """The coding agent of ``route`` and its model, for work that needs an agent's hands."""
        head, _, model = route.partition("/")
        gateway = self.agents.get(head)
        if gateway is None or not model:
            raise ValidationFailed(f"{route!r} is not a coding agent's model")
        if why := gateway.agent.missing():
            raise GatewayUnavailable(why)
        return gateway.agent, model

    # What there is

    async def check(self, *, agents: bool = False) -> None:
        """Ask every server for its models, and with ``agents`` every installed agent too."""
        asks = [server.check() for server in self.servers.values()]
        if agents:
            asks += [_ask(agent) for agent in self.agents.values()]
        await asyncio.gather(*asks)

    def choices(self) -> list[ModelChoice]:
        """Every model known now, servers first."""
        found = [
            (server.id, "server", route) for server in self.servers.values()
            for route in server.routes
        ] + [
            (gateway.agent.id, "agent", gateway.agent.prefix + model)
            for gateway in self.agents.values() for model in gateway.state.models
        ]  # fmt: skip
        return [self._choice(source, kind, route) for source, kind, route in found]

    def _choice(self, source: str, kind: str, route: str) -> ModelChoice:
        info = self.capabilities(route)
        agent = self.agents.get(source)
        # An agent says nothing of its context, so what is assumed for it is not shown.
        window = info.max_context if agent is None else None
        thinks = (
            bool(agent.state.efforts) if agent is not None
            else ModelCapability.EXTENDED_THINKING in info.capabilities
        )  # fmt: skip
        return ModelChoice(
            route=route, name=info.display_name or route, source=source,
            kind="agent" if kind == "agent" else "server", locality=info.locality,
            family=info.family, context_window=window or None, thinking=thinks,
        )  # fmt: skip

    def problems(self, lineup: Lineup) -> list[str]:
        """Why seats of ``lineup`` cannot be filled, as far as the sources have said."""
        if self.closed is not None:
            return []
        out: dict[str, None] = {}
        for role, key in lineup.roles().items():
            route = lineup.models[key].route
            source = self._source(route)
            if source is None:
                out[f"{role}: no model source serves {route!r}"] = None
            elif isinstance(source, Server):
                if source.error:
                    out[source.error] = None
                elif source.checked and route not in source.routes:
                    out[f"{role}: {source.name} does not serve {route!r}"] = None
            elif (state := source.state).state not in ("ready", "unchecked"):
                out[state.detail or f"{source.agent.name} is not ready"] = None
            elif state.models and route.removeprefix(source.agent.prefix) not in state.models:
                out[f"{role}: {source.agent.name} has no model {route!r}"] = None
        return list(out)

    def health(self, lineup: Lineup | None) -> GatewayHealth:
        if self.closed is not None:
            return GatewayHealth(detail=self.closed)
        states = [g.state for g in self.agents.values()]
        if not self.servers and all(s.state == "missing" for s in states):
            return GatewayHealth(state="unset", detail="no model source is set up")
        if lineup is not None:
            errors = self.problems(lineup)
            if not errors:
                return GatewayHealth()
            return GatewayHealth(
                state="degraded", errors=errors,
                detail=f"{len(errors)} problem(s) with the models of lineup {lineup.name!r}",
            )  # fmt: skip
        down = [s.error for s in self.servers.values() if s.error]
        if self.servers and len(down) == len(self.servers) and not _any_agent(states):
            return GatewayHealth(state="unavailable", detail=down[0], errors=down)
        return GatewayHealth()


def _starts(agent: Agent) -> tuple[object, ...]:
    return agent.name, agent.locality, agent.start(), dict(agent.env)


def _any_agent(states: list[AgentState]) -> bool:
    return any(s.state in ("ready", "unchecked") for s in states)


async def _ask(agent: AcpGateway) -> None:
    await agent.check()


async def find_local_servers(known: list[str]) -> list[tuple[str, str, int]]:
    """Name, address and model count of each common server answering on this machine that is
    not in ``known`` already."""
    ports = {httpx.URL(url).port for url in known if classify_locality(url) == "local"}

    async def ask(name: str, url: str) -> tuple[str, str, int] | None:
        if httpx.URL(url).port in ports:
            return None
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(f"{url}/models")
            models = response.json().get("data") if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        return (name, url, len(models)) if isinstance(models, list) else None

    found = await asyncio.gather(*(ask(name, url) for name, url in LOCAL_SERVERS))
    return [server for server in found if server is not None]


_: type[LLMGateway] = ModelAccess
