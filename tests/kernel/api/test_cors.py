"""§17 CORS: same-origin by default, an explicit allow-list otherwise."""

from __future__ import annotations

import httpx

from protoneo.api.factory import create_app
from protoneo.runtime.context import KernelContext

BASE = "http://127.0.0.1:5002"
FOREIGN = "http://evil.example"


def _preflight(origin: str) -> dict[str, str]:
    return {"Origin": origin, "Access-Control-Request-Method": "GET"}


def _cors_headers(response: httpx.Response) -> list[str]:
    return [k for k in response.headers if k.lower().startswith("access-control-")]


async def test_foreign_preflight_gets_no_allow_headers(client: httpx.AsyncClient) -> None:
    response = await client.options("/api/v1/health", headers=_preflight(FOREIGN))
    assert response.status_code == 403
    assert _cors_headers(response) == []


async def test_allow_list_origin_gets_credentialed_headers(ctx: KernelContext) -> None:
    allowed = "http://localhost:5173"
    app = create_app(ctx, [], cors_origins=[allowed])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
        ok = await c.options("/api/v1/health", headers=_preflight(allowed))
        assert ok.status_code == 204
        assert ok.headers["access-control-allow-origin"] == allowed
        assert ok.headers["access-control-allow-credentials"] == "true"
        denied = await c.options("/api/v1/health", headers=_preflight(FOREIGN))
        assert _cors_headers(denied) == []


async def test_wildcard_never_carries_credentials(ctx: KernelContext) -> None:
    app = create_app(ctx, [], cors_origins=["*"])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
        response = await c.options("/api/v1/health", headers=_preflight(FOREIGN))
        assert response.headers["access-control-allow-origin"] == "*"
        assert "access-control-allow-credentials" not in response.headers
