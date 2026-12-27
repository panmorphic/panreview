"""§16: the OpenAPI document lists every implemented route."""

from __future__ import annotations

import httpx

IMPLEMENTED = {
    ("get", "/health"), ("get", "/apps"),
    ("get", "/settings"), ("put", "/settings"),
    ("get", "/connections"), ("post", "/connections/check"), ("get", "/connections/local"),
    ("put", "/connections/{id}"), ("delete", "/connections/{id}"), ("post", "/models/test"),
    ("get", "/lineups"), ("post", "/lineups"), ("get", "/readiness"),
    ("post", "/sources"), ("get", "/sources"), ("get", "/sources/{id}"),
    ("get", "/sources/{id}/spans"), ("get", "/sources/{id}/search"),
    ("get", "/sources/{id}/file"), ("get", "/sources/{id}/markdown"),
    ("get", "/sources/{id}/files"),
    ("post", "/runs"), ("get", "/runs"), ("get", "/runs/{id}"),
    ("post", "/runs/{id}/start"), ("post", "/runs/{id}/pause"),
    ("post", "/runs/{id}/resume"), ("post", "/runs/{id}/cancel"),
    ("get", "/runs/{id}/turns"), ("get", "/runs/{id}/turns/{turn_id}"),
    ("post", "/runs/{id}/turns/{turn_id}/response"), ("post", "/runs/{id}/interventions"),
    ("get", "/runs/{id}/ledger"), ("get", "/runs/{id}/state"),
    ("get", "/runs/{id}/labels"), ("get", "/runs/{id}/metrics"),
    ("post", "/runs/{id}/reports"), ("get", "/runs/{id}/reports"),
    ("get", "/runs/{id}/reports/{report_id}"), ("put", "/runs/{id}/reports/{report_id}"),
    ("get", "/runs/{id}/export"), ("get", "/runs/{id}/events"),
}  # fmt: skip


async def test_openapi_lists_every_implemented_route(api: httpx.AsyncClient) -> None:
    doc = (await api.get("/api/v1/openapi.json")).json()
    found = {
        (method, path.removeprefix("/api/v1"))
        for path, ops in doc["paths"].items()
        for method in ops
    }
    assert IMPLEMENTED <= found, sorted(IMPLEMENTED - found)
    assert doc["paths"]["/api/v1/runs/{id}/events"]["get"]["x-websocket"] is True
