"""Where models come from, as Settings shows and changes it.

``GET /connections`` lists the model servers and the coding agents with what
each said last; it asks nobody. ``POST /connections/check`` asks them now, the
agents only on request because asking starts them. ``PUT`` and ``DELETE
/connections/{id}`` change a server, and the next call uses the change. ``GET
/connections/local`` looks for model servers on this machine. ``POST
/models/test`` sends one short prompt to a model. Keys never leave the server: a
response only says whether one is set. An extra ACP agent is a program to run,
so it is added in ``settings.json`` by hand and never through this API.
"""

from __future__ import annotations

import json
import time
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from panreview.core.errors import NotFound, ValidationFailed
from panreview.core.spec import InferenceParams
from panreview.llm.access import (
    LOCAL_SERVERS,
    Server,
    find_local_servers,
)
from panreview.llm.errors import sanitize_error_message
from panreview.llm.gateway_acp import AcpGateway
from panreview.llm.model_identity import classify_locality
from panreview.llm.types import (
    ChatMessage,
    JsonSchemaFormat,
    LLMRequest,
    Locality,
    ModelCapability,
)
from panreview.runtime.context import KernelContext
from panreview.store.preferences import AgentCommand, Connection, Preferences, slug

__all__ = ["Connections", "connections_of", "connections_router"]


class ServerView(BaseModel):
    id: str
    name: str
    url: str
    locality: Locality
    editable: bool
    """False for the server the environment names; change it there."""
    enabled: bool
    has_key: bool
    api_key_env: str
    state: Literal["ready", "failed", "unchecked", "off"]
    detail: str | None = None
    models: int = 0


class AgentView(BaseModel):
    id: str
    name: str
    locality: Locality
    installed: bool
    state: Literal["ready", "signed_out", "missing", "failed", "unchecked", "off"]
    detail: str | None = None
    sign_in: str
    models: int = 0
    editable: bool
    """True for an agent the user added by its command."""
    command: list[str] = []


class Connections(BaseModel):
    servers: list[ServerView]
    agents: list[AgentView]


class ServerSave(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    url: str
    api_key: str | None = None
    """None keeps the stored key; an empty string removes it."""
    api_key_env: str = ""
    enabled: bool = True


class LocalServer(BaseModel):
    id: str
    name: str
    url: str
    models: int


class LocalServers(BaseModel):
    found: list[LocalServer]
    looked_at: list[str]


class ModelTest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route: str = Field(min_length=1)


class ModelTestResult(BaseModel):
    ok: bool
    seconds: float
    json_schema: bool = False
    """The model kept to a schema it was given, so seats can ask it to."""
    error: str | None = None


def _server(server: Server, entry: Connection | None) -> ServerView:
    state: Literal["ready", "failed", "unchecked"] = (
        "failed" if server.error else "ready" if server.checked else "unchecked"
    )
    return ServerView(
        id=server.id, name=server.name, url=server.gateway.api_base, locality=server.locality,
        editable=entry is not None, enabled=True,
        has_key=server.gateway.has_key, api_key_env=entry.api_key_env if entry else "",
        state=state, detail=server.error, models=len(server.routes),
    )  # fmt: skip


def _agent(gateway: AcpGateway, entry: AgentCommand | None) -> AgentView:
    said, agent = gateway.state, gateway.agent
    return AgentView(
        id=agent.id, name=agent.name, locality=agent.locality,
        installed=said.state != "missing", state=said.state, detail=said.detail,
        sign_in=agent.sign_in, models=len(said.models),
        editable=entry is not None, command=entry.command if entry else [],
    )  # fmt: skip


def connections_of(ctx: KernelContext) -> Connections:
    """The body of ``GET /connections``."""
    saved = ctx.preferences.get()
    entries = {c.id: c for c in saved.connections}
    extra = {a.id: a for a in saved.agents}
    servers = [_server(s, entries.get(s.id)) for s in ctx.models.servers.values()]
    agents = [_agent(a, extra.get(a.agent.id)) for a in ctx.models.agents.values()]
    servers += [
        ServerView(
            id=c.id, name=c.name, url=c.url, locality=classify_locality(c.url),
            editable=True, enabled=False, has_key=bool(c.api_key), state="off",
            api_key_env=c.api_key_env,
        )
        for c in saved.connections if not c.enabled
    ]  # fmt: skip
    agents += [
        AgentView(
            id=a.id, name=a.name, locality=a.locality, installed=True, state="off", sign_in="",
            editable=True, command=a.command,
        )
        for a in saved.agents if not a.enabled
    ]  # fmt: skip
    return Connections(servers=servers, agents=agents)


def _change(ctx: KernelContext, id: str, entry: Connection | None) -> None:
    """Put ``entry`` in Settings at ``id``, or take it out, and follow the change."""

    def edit(saved: Preferences) -> Preferences:
        kept = [e for e in saved.connections if e.id != id]
        return saved.model_copy(update={"connections": [*kept, entry] if entry else kept})

    ctx.models.apply(ctx.preferences.change(edit))


def connections_router(ctx: KernelContext) -> APIRouter:
    router = APIRouter(tags=["models"])

    @router.get("/connections")
    async def list_connections() -> Connections:
        """Model servers and coding agents with what each said last."""
        return connections_of(ctx)

    @router.post("/connections/check")
    async def check_connections(agents: bool = False) -> Connections:
        """Ask every server for its models; with ``agents`` also start each installed agent."""
        await ctx.models.check(agents=agents)
        return connections_of(ctx)

    @router.get("/connections/local")
    async def look_for_servers() -> LocalServers:
        """Model servers answering on this machine that Settings does not have yet."""
        known = [s.gateway.api_base for s in ctx.models.servers.values()]
        found = await find_local_servers(known)
        return LocalServers(
            found=[LocalServer(id=slug(n), name=n, url=u, models=m) for n, u, m in found],
            looked_at=[url for _, url in LOCAL_SERVERS],
        )

    @router.put("/connections/{id}")
    async def save_server(id: str, body: ServerSave) -> Connections:
        """Add or change a model server and ask it for its models."""
        old = next((c for c in ctx.preferences.get().connections if c.id == id), None)
        key = body.api_key if body.api_key is not None else (old.api_key if old else "")
        try:
            entry = Connection.model_validate({**body.model_dump(), "id": id, "api_key": key})
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
            raise ValidationFailed(errors=errors) from exc
        _change(ctx, id, entry)
        server = ctx.models.servers.get(id)
        if server is not None:
            await server.check()
        return connections_of(ctx)

    @router.delete("/connections/{id}")
    async def delete_server(id: str) -> Connections:
        if all(c.id != id for c in ctx.preferences.get().connections):
            raise NotFound(f"Settings has no model server {id!r}")
        _change(ctx, id, None)
        return connections_of(ctx)

    @router.post("/models/test")
    async def test_model(body: ModelTest) -> ModelTestResult:
        """Send one short prompt and see whether the model answers and keeps to a schema."""
        return await try_model(ctx, body.route)

    return router


_STRUCTURED = ModelCapability.STRUCTURED_OUTPUT
_SCHEMA = {
    "type": "object", "properties": {"word": {"type": "string", "enum": ["ready"]}},
    "required": ["word"], "additionalProperties": False,
}  # fmt: skip


async def try_model(ctx: KernelContext, route: str) -> ModelTestResult:
    """One small call. A server that refuses the schema gets the prompt again without it."""
    started = time.monotonic()
    ask = ChatMessage(role="user", content='Reply with the JSON object {"word": "ready"}.')
    request = LLMRequest(
        model=route, messages=[ask], inference=InferenceParams(max_tokens=2000),
        response_format=JsonSchemaFormat(name="ready", json_schema=_SCHEMA),
    )  # fmt: skip
    # A gateway sends the schema only for a model known to take one, so say that it does.
    info = ctx.models.capabilities(route)
    capable = info.model_copy(update={"capabilities": info.capabilities | {_STRUCTURED}})
    ok, keeps, error = False, False, None
    is_agent = route.split("/", 1)[0] in ctx.models.agents
    for strict in (False,) if is_agent else (True, False):
        ctx.models.declare({route: capable if strict else info})
        try:
            result = await ctx.models.generate(
                request if strict else request.model_copy(update={"response_format": None})
            )
        except Exception as exc:  # noqa: BLE001  # each provider has error classes of its own
            error = sanitize_error_message(getattr(exc, "detail", None) or exc)[:400]
            continue
        ok, error = bool(result.content.strip()), None
        try:
            keeps = strict and json.loads(result.content) == {"word": "ready"}
        except ValueError:
            keeps = False
        break
    ctx.models.declare({route: capable if keeps else info})
    seconds = round(time.monotonic() - started, 1)
    return ModelTestResult(
        ok=ok, seconds=seconds, json_schema=keeps,
        error=error if error or ok else "the model answered with nothing",
    )  # fmt: skip
