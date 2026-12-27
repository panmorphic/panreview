"""The kernel application factory (architecture §15, §16, §17).

``create_app(ctx, manifests)`` builds the FastAPI app around one
``KernelContext``: problem+json handlers, the token-guarded ``/api/v1``
router with every app's router under ``/api/v1/apps/{name}``, the web UI at
``/``, the token guard and same-origin CORS. The caller owns the context and
closes it; the app lifespan runs app migrations, marks report builds a stop cut
off as failed (``interrupted``), then runs app startup hooks and run recovery.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager

from fastapi import FastAPI

from protoneo import __version__
from protoneo.api.auth import AuthMiddleware, load_or_create_token
from protoneo.api.caching import HttpCacheMiddleware
from protoneo.api.cors import CorsGuard, cors_origins_from_env
from protoneo.api.problems import install_problem_handlers
from protoneo.api.v1 import V1_PREFIX, v1_router
from protoneo.api.v1.events import document_websockets
from protoneo.api.v1.jobs import Jobs
from protoneo.api.webui import mount_webui
from protoneo.runtime.context import KernelContext
from protoneo.runtime.manifest import AppManifest, migrate_app, register_app

__all__ = ["create_app"]

log = logging.getLogger(__name__)


def create_app(
    ctx: KernelContext,
    manifests: Sequence[AppManifest] = (),
    *,
    token: str | None = None,
    ui: bool = False,
    cors_origins: Sequence[str] | None = None,
) -> FastAPI:
    """Build the server app. Manifests not yet registered on ``ctx`` are registered here;
    their migrations run in the lifespan. ``ui`` also serves the built web app."""
    for manifest in manifests:
        register_app(ctx, manifest)
    jobs = Jobs()
    app = FastAPI(
        title="ProtoNeo", version=__version__, lifespan=_lifespan(ctx, jobs),
        openapi_url=f"{V1_PREFIX}/openapi.json", docs_url=f"{V1_PREFIX}/docs", redoc_url=None,
    )  # fmt: skip
    app.state.token = token or load_or_create_token(ctx.home)
    app.state.ctx = ctx
    install_problem_handlers(app)
    app.include_router(v1_router(ctx, jobs))
    document_websockets(app)
    if ui:
        mount_webui(app)
    app.add_middleware(HttpCacheMiddleware)
    app.add_middleware(AuthMiddleware, token=app.state.token)
    origins = cors_origins_from_env() if cors_origins is None else list(cors_origins)
    app.add_middleware(CorsGuard, origins=origins)
    return app


def _lifespan(
    ctx: KernelContext, jobs: Jobs
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        apps = sorted(ctx.apps.values(), key=lambda manifest: manifest.name)
        for manifest in apps:
            await migrate_app(ctx, manifest)
        interrupted = await ctx.reports.fail_interrupted(lambda row: ctx.events.publish([row]))
        if interrupted:
            log.warning("marked %d report build(s) interrupted by the last stop", len(interrupted))
        async with AsyncExitStack() as stack:
            stack.push_async_callback(jobs.close)
            for manifest in apps:
                if manifest.on_startup is not None:
                    await manifest.on_startup(ctx)
                if manifest.on_shutdown is not None:
                    stack.push_async_callback(manifest.on_shutdown, ctx)
            resumed = await ctx.runs.recover()
            if resumed:
                log.info("resumed %d run(s): %s", len(resumed), ", ".join(resumed))
            yield

    return lifespan
