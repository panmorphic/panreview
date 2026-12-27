"""Settings over the API: a saved server is used at once and its key never comes back."""

from __future__ import annotations

import json
import sys

import httpx
import pytest

from panreview.llm.gateway_litellm import LiteLLMGateway
from panreview.llm.types import LLMRequest, LLMResult, ModelInfo
from panreview.runtime.context import KernelContext

DESK = {"name": "Desk", "url": "http://127.0.0.1:9/v1", "api_key": "sk-live-123"}


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> list[LLMRequest]:
    """Every model server serves ``m`` and refuses a schema. Returns what they were asked."""
    asked: list[LLMRequest] = []

    async def discover(*_: object, **__: object) -> dict[str, ModelInfo]:
        return {"m": ModelInfo(model_id="m", provider="x", locality="local", max_context=32768)}

    async def generate(self: LiteLLMGateway, req: LLMRequest, *, on_token: object) -> LLMResult:
        asked.append(req)
        if req.response_format is not None:
            raise RuntimeError("no grammar support")
        return LLMResult(content='{"word": "ready"}', model_served=req.model)

    monkeypatch.setattr("panreview.llm.gateway_discovery.fetch_model_info", discover)
    monkeypatch.setattr(LiteLLMGateway, "generate", generate)
    return asked


async def test_a_server_added_in_settings_can_fill_every_seat(
    api: httpx.AsyncClient, ctx: KernelContext, server: list[LLMRequest]
) -> None:
    saved = await api.put("/api/v1/connections/desk", json=DESK)
    assert "sk-live-123" not in saved.text
    [shown] = [s for s in saved.json()["servers"] if s["id"] == "desk"]
    assert (shown["has_key"], shown["state"], shown["models"]) == (True, "ready", 1)

    # Saving again without a key keeps the stored one.
    await api.put("/api/v1/connections/desk", json={"name": "Desk 2", "url": DESK["url"]})
    [stored] = json.loads(ctx.preferences.path.read_text())["connections"]
    assert (stored["name"], stored["api_key"]) == ("Desk 2", DESK["api_key"])

    tried = (await api.post("/api/v1/models/test", json={"route": "desk/m"})).json()
    assert (tried["ok"], tried["json_schema"]) == (True, False)
    assert [r.model for r in server] == ["m", "m"]

    made = await api.post("/api/v1/lineups", json={"route": "desk/m", "name": "mine"})
    assert made.status_code == 201, made.text
    assert ctx.lineup is not None
    assert {m.route for m in ctx.lineup.models.values()} == {"desk/m"}
    outside = await api.put("/api/v1/lineups/mine", json={"base": "../settings"})
    assert (outside.status_code, "lineup name" in outside.text) == (422, True), outside.text
    assert (await api.get("/api/v1/readiness")).json()["health"]["gateway"]["state"] == "ok"

    gone = await api.delete("/api/v1/connections/desk")
    assert all(s["id"] != "desk" for s in gone.json()["servers"])
    assert (await api.delete("/api/v1/connections/desk")).status_code == 404


@pytest.mark.parametrize(
    ("id", "body", "said"),
    [
        ("claude", DESK, "built-in name"),
        ("desk", DESK | {"url": "ftp://x"}, "must start with http"),
        ("desk", DESK | {"url": "http://me:pw@x/v1"}, "must not hold credentials"),
    ],
)
async def test_a_server_that_cannot_work_is_refused(
    api: httpx.AsyncClient, id: str, body: dict[str, str], said: str
) -> None:
    answer = await api.put(f"/api/v1/connections/{id}", json=body)
    assert answer.status_code == 422 and said in answer.text


async def test_the_document_switches_reach_the_parser(
    api: httpx.AsyncClient, ctx: KernelContext
) -> None:
    reading = ctx.sources._reading
    assert reading() is None
    settings = (await api.get("/api/v1/settings")).json()
    settings["documents"]["ocr"] = True
    assert (await api.put("/api/v1/settings", json=settings)).status_code == 200
    assert reading() == {"do_ocr": True}


async def test_no_request_can_add_a_program_to_run(api: httpx.AsyncClient) -> None:
    body = {"agents": [{"id": "x", "name": "X", "command": [sys.executable]}]}
    assert (await api.put("/api/v1/settings", json=body)).status_code == 422
