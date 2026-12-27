"""``GET`` and ``PUT /api/v1/settings``: how documents are read and what may be looked up.

Model servers and agents live in the same file and have their own routes
(``/connections``).
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from panreview.runtime.context import KernelContext
from panreview.store.preferences import DocumentReading, Literature

__all__ = ["Settings", "SettingsChange", "settings_router"]


class Settings(BaseModel):
    documents: DocumentReading
    literature: Literature


class SettingsChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents: DocumentReading | None = None
    literature: Literature | None = None


def _settings(ctx: KernelContext) -> Settings:
    saved = ctx.preferences.get()
    return Settings(documents=saved.documents, literature=saved.literature)


def settings_router(ctx: KernelContext) -> APIRouter:
    router = APIRouter(tags=["settings"])

    @router.get("/settings")
    async def get_settings() -> Settings:
        return _settings(ctx)

    @router.put("/settings")
    async def put_settings(body: SettingsChange) -> Settings:
        """Replace the parts given and keep the others."""
        parts = {k: v for k, v in body if v is not None}
        ctx.preferences.change(lambda saved: saved.model_copy(update=parts))
        return _settings(ctx)

    return router
