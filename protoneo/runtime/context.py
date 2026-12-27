"""KernelContext: the one construction point for kernel services (architecture §15.2).

``open_kernel`` opens the store, loads the lineup, asks the model servers what
they serve, and wires the services. ``ctx.models`` holds every model source and
says whether the lineup's seats can be filled. With ``degraded_ok`` (the server)
a source that does not answer does not abort startup, and Settings can mend it
while the server runs.
The CLI and the API server each build one context and pass it down; nothing
reads a module global (rule 3). Tests inject ``llm`` (a ``ScriptedLLM``) and
``parse_fn`` so no network or worker process is involved.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from protoneo.core.errors import Conflict, ProtoNeoError, ValidationFailed
from protoneo.core.spec import LLMCacheMode, Span
from protoneo.ensemble.runner import EnsembleRunner
from protoneo.llm.access import GatewayHealth, ModelAccess
from protoneo.llm.active import ActiveLineup
from protoneo.llm.cache import CachedGateway, parse_cache_mode
from protoneo.llm.gateway import LLMGateway
from protoneo.llm.lineup import Lineup
from protoneo.llm.lineup_edit import one_model, read_active
from protoneo.llm.node_gate import NodeGate
from protoneo.llm.vision import image_describer
from protoneo.policy.base import Policy
from protoneo.policy.generic import GenericPolicy
from protoneo.probes.interview import InterviewProbe
from protoneo.probes.reader import Reader
from protoneo.probes.report import ReportBuilder
from protoneo.protocols.registry import ProtocolRegistry, default_registry
from protoneo.runtime.events import EventService, gate_reporter
from protoneo.runtime.manifest import AppManifest, migrate_app, register_app
from protoneo.runtime.service import RunService
from protoneo.runtime.tokens import TokenHub
from protoneo.sources.notes import NoteBook
from protoneo.sources.service import ParseFn, SourceService
from protoneo.store import Store
from protoneo.store.paths import db_path as default_db_path
from protoneo.store.paths import protoneo_home
from protoneo.store.preferences import PreferencesFile
from protoneo.tools.registry import ToolRegistry, default_tool_registry

__all__ = ["GatewayHealth", "KernelContext", "build_context", "open_kernel"]

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class KernelContext:
    home: Path
    store: Store
    sources: SourceService
    runs: RunService
    llm: LLMGateway
    lineups: ActiveLineup
    """The active lineup; ``lineup`` reads it. Settings can switch it while serving."""
    tools: ToolRegistry
    protocols: ProtocolRegistry
    events: EventService
    tokens: TokenHub
    reports: ReportBuilder
    interviews: InterviewProbe
    ensembles: EnsembleRunner
    models: ModelAccess
    """Every model source. ``llm`` calls it unless a gateway was injected."""
    preferences: PreferencesFile
    lineup_error: str | None
    """Why the lineup named at startup could not be loaded."""
    node_gate: NodeGate | None
    """The per-node model gate inside ``llm`` (D-43); None when a gateway was injected."""
    http_transport: httpx.AsyncBaseTransport | None
    notes: NoteBook
    reader: Reader
    # Kernel-owned registries filled while apps register. ``policies`` is the
    # same dict the RunService reads, so policies built from manifest
    # factories (which need this context) reach runs without a module global.
    policies: dict[str, Policy] = field(default_factory=dict)
    llm_cache: LLMCacheMode = "off"
    """The cache mode ``llm`` runs in (architecture section 13)."""
    apps: dict[str, AppManifest] = field(default_factory=dict)
    app_state: dict[str, Any] = field(default_factory=dict)
    """Services an app builds for this context, keyed by app name (rule 3: no module globals)."""

    @property
    def lineup(self) -> Lineup | None:
        return self.lineups.current

    @property
    def gateway_health(self) -> GatewayHealth:
        """Whether seats can be filled, from what the sources said last."""
        if self.lineup is None and self.lineup_error is not None:
            return GatewayHealth(state="unavailable", detail=self.lineup_error)
        return self.models.health(self.lineup)

    @property
    def seats(self) -> Lineup:
        """The lineup in use, for work that cannot start without a model."""
        if self.lineup is None:
            raise Conflict(
                "no model is chosen: pick one in Settings, or pass --model ROUTE "
                "(`protoneo models` lists them)"
            )
        return self.lineup

    async def close(self) -> None:
        """Stop reader answers (stored as interrupted), run tasks (their runs stay
        resumable), the parser pool and the store."""
        async with AsyncExitStack() as stack:
            stack.push_async_callback(self.store.close)
            stack.push_async_callback(self.sources.close)
            stack.push_async_callback(self.runs.close)
            stack.push_async_callback(self.reader.close)


async def open_kernel(
    *,
    policies: Mapping[str, Policy],
    lineup: str | None = None,
    model: str | None = None,
    db_path: Path | None = None,
    home: Path | None = None,
    llm: LLMGateway | None = None,
    parse_fn: ParseFn | None = None,
    manifests: Sequence[AppManifest] = (),
    llm_cache: LLMCacheMode | None = None,
    ask_models: bool = True,
) -> KernelContext:
    """Open the kernel. ``lineup`` defaults to ``PROTONEO_LINEUP``, then the one Settings made
    active. ``model`` puts every seat on one route instead, for this context only. A given
    ``llm`` is used as is, without discovery. ``llm_cache`` defaults to
    ``PROTONEO_LLM_CACHE``, then ``off``. ``ask_models=False`` asks no model source what it
    serves, for a command that calls none."""
    return await build_context(
        home or protoneo_home(), llm, policies=policies, lineup=lineup, model=model,
        db_path=db_path, parse_fn=parse_fn, manifests=manifests, llm_cache=llm_cache,
        ask_models=ask_models,
    )  # fmt: skip


async def build_context(
    home: Path,
    llm: LLMGateway | None = None,
    *,
    manifests: Sequence[AppManifest] = (),
    policies: Mapping[str, Policy] | None = None,
    lineup: str | None = None,
    model: str | None = None,
    db_path: Path | None = None,
    parse_fn: ParseFn | None = None,
    degraded_ok: bool = False,
    http_transport: httpx.AsyncBaseTransport | None = None,
    llm_cache: LLMCacheMode | None = None,
    default_llm_cache: LLMCacheMode = "off",
    ask_models: bool = True,
) -> KernelContext:
    """Open the store with kernel migrations, then each app's, and wire the services.

    The database defaults to ``PROTONEO_DB`` or ``<home>/data/protoneo.db``.
    ``policies`` are registered before the manifests' own policies. The kernel
    ``GenericPolicy`` is always registered as ``generic`` unless ``policies``
    names another one, so a run works with no app installed. ``degraded_ok``
    leaves a lineup that cannot run to ``gateway_health`` instead of raising.
    ``http_transport`` replaces the network where an app fetches a page.
    ``llm_cache`` (default ``PROTONEO_LLM_CACHE``, then ``default_llm_cache``)
    wraps the gateway in a ``CachedGateway``. ``protoneo serve`` passes
    ``capture`` as the default so every served run keeps its cassette. Under
    ``replay_strict`` no gateway is contacted, so a replay runs offline with
    the lineup's declared models.
    """
    preferences = PreferencesFile(home)
    loaded, lineup_error = (None, None) if model else _load_lineup(home, lineup, degraded_ok)
    mode = parse_cache_mode(llm_cache or os.environ.get("PROTONEO_LLM_CACHE") or default_llm_cache)
    models = ModelAccess(
        preferences.get(), loaded,
        closed="replay_strict makes no model calls" if mode == "replay_strict" else None,
    )  # fmt: skip
    gateway = llm
    node_gate: NodeGate | None = None
    if gateway is None:
        if ask_models and mode != "replay_strict":
            await models.check(agents=_needs_agents(models, loaded, model))
        if model is not None:
            loaded = _one_model(models, model)
        elif loaded is not None and not degraded_ok and (errors := models.problems(loaded)):
            raise ValidationFailed(f"lineup {loaded.name!r} cannot run", errors=errors)
        # Inside the cache, so a cached answer never waits for a node (D-43).
        node_gate = NodeGate(models, loaded.node_slots() if loaded is not None else {})
        gateway = node_gate
    path = db_path or default_db_path({**os.environ, "PROTONEO_HOME": str(home)})
    store = await Store.open(path)
    try:
        if mode != "off":
            gateway = CachedGateway(gateway, store, mode)
        registered = {GenericPolicy.name: GenericPolicy(), **(policies or {})}
        ctx = _wire(
            home, store, gateway, loaded, registered, parse_fn,
            _Extras(models, preferences, lineup_error, http_transport, mode, node_gate),
        )  # fmt: skip
        if node_gate is not None:
            node_gate.on_wait = gate_reporter(ctx.events)
        for manifest in sorted(manifests, key=lambda item: item.name):
            await migrate_app(ctx, manifest)
        for manifest in manifests:
            register_app(ctx, manifest)
        return ctx
    except BaseException:
        await store.close()
        raise


def _load_lineup(
    home: Path, lineup: str | None, degraded_ok: bool
) -> tuple[Lineup | None, str | None]:
    chosen = lineup or os.environ.get("PROTONEO_LINEUP") or read_active(home)
    try:
        return (Lineup.load(chosen, home=home) if chosen else None), None
    except ProtoNeoError as exc:
        if not degraded_ok:
            raise
        log.warning("lineup %s: %s", chosen, exc.detail)
        return None, exc.detail


def _needs_agents(models: ModelAccess, lineup: Lineup | None, model: str | None) -> bool:
    """Whether an agent must be asked now: asking starts it, so only when a seat needs one."""
    routes = [model] if model else [m.route for m in lineup.models.values()] if lineup else []
    return any(route.split("/", 1)[0] in models.agents for route in routes)


def _one_model(models: ModelAccess, route: str) -> Lineup:
    known = {choice.route for choice in models.choices()}
    if models.closed is None and route not in known:
        raise ValidationFailed(
            f"no model source serves {route!r}", errors=[f"available: {r}" for r in sorted(known)]
        )
    lineup = Lineup.model_validate(one_model("one-model", route, models.capabilities(route)))
    models.declare(lineup.model_infos())
    return lineup


@dataclass(frozen=True)
class _Extras:
    models: ModelAccess
    preferences: PreferencesFile
    lineup_error: str | None
    transport: httpx.AsyncBaseTransport | None
    llm_cache: LLMCacheMode
    node_gate: NodeGate | None


def _wire(
    home: Path,
    store: Store,
    llm: LLMGateway,
    lineup: Lineup | None,
    policies: dict[str, Policy],
    parse_fn: ParseFn | None,
    extras: _Extras,
) -> KernelContext:
    sources = SourceService(
        store, parse_fn=parse_fn, describe=image_describer(llm),
        reading=lambda: extras.preferences.get().documents.docling(),
    )  # fmt: skip

    async def spans_for(source_ids: list[str]) -> list[Span]:
        return [span for sid in source_ids for span in await sources.spans(sid)]

    async def ingest_transcript(text: str, title: str) -> list[Span]:
        row = await sources.ingest_text(text, title=title, kind="transcript")
        if row.status != "ready":
            raise ValidationFailed(f"the transcript {title!r} did not ingest: {row.error}")
        return await sources.spans(row.source_id)

    lineups = ActiveLineup(lineup, gateways=[extras.models], node_gate=extras.node_gate)
    events, tokens = EventService(store), TokenHub()
    protocols, tools = default_registry(), default_tool_registry()
    runs = RunService(
        store, llm=llm, policies=policies, protocols=protocols, tools=tools, events=events,
        tokens=tokens, spans_for=spans_for, lineup=lineups, ingest_text=ingest_transcript,
    )  # fmt: skip
    return KernelContext(
        home=home, store=store, sources=sources, runs=runs, llm=llm, lineups=lineups,
        tools=tools, protocols=protocols, events=events, tokens=tokens,
        reports=ReportBuilder(store, llm, tools), policies=policies,
        ensembles=EnsembleRunner(store, runs, lineups),
        interviews=InterviewProbe(store, llm, tools, policies, spans_for, events=events),
        models=extras.models, preferences=extras.preferences, lineup_error=extras.lineup_error,
        http_transport=extras.transport, node_gate=extras.node_gate,
        llm_cache=extras.llm_cache, notes=NoteBook(store, sources),
        reader=Reader(store, sources, llm, lineups),
    )  # fmt: skip
