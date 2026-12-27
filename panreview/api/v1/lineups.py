"""Lineup files in ``$PANREVIEW_HOME/lineups`` and their editing from Settings.

``GET /lineups`` lists each file, whether it is the active lineup, its roles
with the route, node, family and context window each resolves to, and the
per-node swap warnings of its phase order. A file that fails validation is
listed with its error instead of being hidden. ``GET /lineups/choices`` lists
the models a role can take: what every model server serves and what every
signed-in agent offers. ``POST /lineups`` puts every seat on one model, which is
how a new user starts. ``PUT /lineups/{name}`` binds roles to models and saves
the file (a dated ``.bak`` keeps the one it replaces); ``POST
/lineups/{name}/activate`` makes a lineup active for new work without a restart.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from panreview.api.v1.schemas import Page
from panreview.core.errors import NotFound, PanReviewError, ValidationFailed
from panreview.llm.access import ModelChoice
from panreview.llm.lineup import Lineup
from panreview.llm.lineup_edit import (
    RoleChoice,
    assign,
    one_model,
    phase_plan,
    save,
    write_active,
)
from panreview.runtime.context import KernelContext

__all__ = [
    "LineupChoices",
    "LineupCreate",
    "LineupFiles",
    "LineupRole",
    "LineupSave",
    "LineupSummary",
    "lineups_router",
]


class LineupRole(BaseModel):
    role: str
    model_key: str
    route: str
    thinking: bool
    family: str = ""
    context_window: int | None = None
    node: str = ""
    locality: str = "cloud"


class LineupSummary(BaseModel):
    name: str
    active: bool
    valid: bool
    error: str | None = None
    roles: list[LineupRole] = []
    warnings: list[str] = []
    """Phase orders that make a node swap more than it must (``Lineup.order_conflicts``)."""


class LineupChoices(BaseModel):
    models: list[ModelChoice]
    errors: list[str] = []
    """What a source that gave no models said."""


class LineupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route: str = Field(min_length=1)
    name: str = "default"
    context_window: int | None = Field(default=None, ge=4096)
    """How much text the model reads at once, where its server does not say or says too much."""


class LineupSave(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: dict[str, RoleChoice] = Field(default_factory=dict)
    base: str | None = None
    """The lineup to start from; default the file of this name, else the active lineup."""
    activate: bool = False


def _summary(ctx: KernelContext, name: str) -> LineupSummary:
    active = ctx.lineup is not None and ctx.lineup.name == name
    try:
        lineup = Lineup.load(name, home=ctx.home)
    except PanReviewError as exc:
        errors = getattr(exc, "errors", [])
        detail = "; ".join([exc.detail, *errors]) if errors else exc.detail
        return LineupSummary(name=name, active=active, valid=False, error=detail)
    roles, infos = [], lineup.model_infos()
    for role in lineup.roles():
        binding = lineup.resolve(role)
        roles.append(LineupRole(
            role=role, model_key=binding.model_key, route=binding.route,
            thinking=binding.thinking, family=binding.family,
            context_window=binding.context_window, node=binding.node,
            locality=infos[binding.route].locality,
        ))  # fmt: skip
    warnings = lineup.order_conflicts(phase_plan(lineup))
    return LineupSummary(name=name, active=active, valid=True, roles=roles, warnings=warnings)


class LineupFiles:
    """The lineup files' summaries, each file parsed again only once it changes.

    Every page reads them through ``/readiness``; parsing the YAML was most of that.
    """

    def __init__(self, ctx: KernelContext) -> None:
        self._ctx = ctx
        self._seen: dict[str, tuple[tuple[int, int], LineupSummary]] = {}

    def page(self) -> Page[LineupSummary]:
        folder = self._ctx.home / "lineups"
        names = sorted(p.stem for p in folder.glob("*.yaml")) if folder.is_dir() else []
        self._seen = {n: seen for n, seen in self._seen.items() if n in names}
        return Page(items=[self._summary(folder, name) for name in names])

    def _summary(self, folder: Path, name: str) -> LineupSummary:
        try:
            st = (folder / f"{name}.yaml").stat()
        except OSError:
            return _summary(self._ctx, name)
        stamp = (st.st_mtime_ns, st.st_size)
        seen = self._seen.get(name)
        if seen is None or seen[0] != stamp:
            seen = self._seen[name] = (stamp, _summary(self._ctx, name))
        active = self._ctx.lineup is not None and self._ctx.lineup.name == name
        summary = seen[1]
        if summary.active != active:
            return summary.model_copy(update={"active": active})
        return summary


def lineups_router(ctx: KernelContext) -> APIRouter:
    router = APIRouter(tags=["models"])
    files = LineupFiles(ctx)

    @router.get("/lineups")
    async def list_lineups() -> Page[LineupSummary]:
        return files.page()

    @router.get("/lineups/choices")
    async def list_choices(fresh: bool = False) -> LineupChoices:
        """Every model known now. ``fresh`` asks the servers and the agents again first."""
        if fresh:
            await ctx.models.check(agents=True)
        errors = [s.error for s in ctx.models.servers.values() if s.error]
        errors += [
            a.state.detail
            for a in ctx.models.agents.values()
            if a.state.state in ("signed_out", "failed") and a.state.detail
        ]
        return LineupChoices(models=ctx.models.choices(), errors=errors)

    @router.post("/lineups", status_code=201)
    async def create_lineup(body: LineupCreate) -> LineupSummary:
        """Put every seat on one model, save it and make it active."""
        if body.route not in {c.route for c in ctx.models.choices()}:
            raise ValidationFailed(f"no model source serves {body.route!r}")
        info = ctx.models.capabilities(body.route)
        if body.context_window is not None:
            info = info.model_copy(update={"max_context": body.context_window})
        save(ctx.home, one_model(body.name, body.route, info))
        _activate(ctx, body.name)
        return _summary(ctx, body.name)

    @router.put("/lineups/{name}")
    async def save_lineup(name: str, body: LineupSave) -> LineupSummary:
        """Bind roles to models and save the file; ``activate`` also makes it active."""
        data = assign(_base_data(ctx, name, body.base), name, body.roles, ctx.models.capabilities)
        save(ctx.home, data)
        if body.activate:
            _activate(ctx, name)
        return _summary(ctx, name)

    @router.post("/lineups/{name}/activate")
    async def activate_lineup(name: str) -> LineupSummary:
        """Make ``name`` the lineup new work resolves roles from. A run's seats stay as
        launched; a job keeps the lineup it launched with."""
        _activate(ctx, name)
        return _summary(ctx, name)

    return router


def _base_data(ctx: KernelContext, name: str, base: str | None) -> dict[str, Any]:
    folder = ctx.home / "lineups"
    chosen = base or (name if (folder / f"{name}.yaml").is_file() else None)
    chosen = chosen or (ctx.lineup.name if ctx.lineup is not None else None)
    if chosen is None:
        raise ValidationFailed("no lineup to start from: name a base lineup")
    path = folder / f"{chosen}.yaml"
    if not path.is_file():
        raise NotFound(f"no lineup file at {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValidationFailed(f"lineup {path} is not a mapping")
    return data


def _activate(ctx: KernelContext, name: str) -> None:
    lineup = Lineup.load(name, home=ctx.home)
    problems = ctx.models.problems(lineup)
    if problems:
        raise ValidationFailed(f"lineup {name!r} cannot run now", errors=problems)
    ctx.lineups.use(lineup)
    write_active(ctx.home, name)
