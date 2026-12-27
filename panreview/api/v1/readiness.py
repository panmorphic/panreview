"""``GET /api/v1/readiness``: what the shell shows on every page, in one read.

Health, the lineup files and the model sources, each in the shape its own route
returns (``/health``, ``/lineups``, ``/connections``), so every page asks once
where it asked three times. Nothing here waits on a server or an agent: it
repeats what each said last.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from panreview.api.v1.connections import Connections, connections_of
from panreview.api.v1.lineups import LineupFiles, LineupSummary
from panreview.api.v1.schemas import Page
from panreview.api.v1.system import Health, health_of
from panreview.runtime.context import KernelContext

__all__ = ["Readiness", "readiness_router"]


class Readiness(BaseModel):
    health: Health
    lineups: Page[LineupSummary]
    connections: Connections


def readiness_router(ctx: KernelContext) -> APIRouter:
    router = APIRouter(tags=["system"])
    lineups = LineupFiles(ctx)

    @router.get("/readiness")
    async def readiness() -> Readiness:
        """``/health``, ``/lineups`` and ``/connections`` in one response."""
        return Readiness(
            health=health_of(ctx), lineups=lineups.page(), connections=connections_of(ctx)
        )

    return router
