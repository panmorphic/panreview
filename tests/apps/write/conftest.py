"""A Write app whose turns run a fake ACP agent (``tests/fixtures/fake_agent.py``)."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest

from panreview.api.factory import create_app
from panreview.apps.review.manifest import ReviewApp
from panreview.apps.write.manifest import WriteApp
from panreview.llm.testing import ScriptedLLM
from panreview.runtime.context import KernelContext, build_context
from panreview.sources.parsers import parse
from panreview.store.preferences import AgentCommand
from tests.apps.review.conftest import LINEUP_YAML, review_respond

FAKE = str(Path(__file__).parents[2] / "fixtures" / "fake_agent.py")
PREFIX = "/api/v1/apps/write"
TEXT = "# Paper\n\nIntro.\n\nEvaluation.\n\nEnd.\n"


class Desk:
    """A client on the app, the author's folder, and shortcuts for a session and its turns."""

    def __init__(self, client: httpx.AsyncClient, ctx: KernelContext, folder: Path) -> None:
        self.client, self.ctx, self.folder = client, ctx, folder
        self.paper = folder / "paper.md"

    def agent(self, mode: str) -> None:
        """The agent ``fake`` behaves as ``mode`` from now on."""
        entry = AgentCommand(
            id="fake", name="Fake", command=[sys.executable, FAKE], env={"FAKE_AGENT": mode}
        )
        edit = {"agents": [entry]}
        self.ctx.models.apply(self.ctx.preferences.change(lambda p: p.model_copy(update=edit)))

    async def session(self, **fields: Any) -> str:
        made = await self.client.post(f"{PREFIX}/sessions", json={
            "workspace_path": str(self.folder), "active_file": "paper.md", **fields,
        })  # fmt: skip
        assert made.status_code == 201, made.text
        return str(made.json()["session_id"])

    async def ask(self, session_id: str, task: str, route: str = "fake/large") -> dict[str, Any]:
        made = await self.client.post(f"{PREFIX}/turns", json={
            "session_id": session_id, "task": task, "route": route,
        })  # fmt: skip
        assert made.status_code == 202, made.text
        return dict(made.json())

    async def settled(self, turn_id: str) -> dict[str, Any]:
        async with asyncio.timeout(15):
            while (turn := (await self.client.get(f"{PREFIX}/turns/{turn_id}")).json())[
                "status"
            ] in ("pending", "running"):
                await asyncio.sleep(0.02)
        return dict(turn)

    async def decide(self, turn_id: str, verdict: str | None) -> httpx.Response:
        return await self.client.put(f"{PREFIX}/turns/{turn_id}/verdict", json={"verdict": verdict})


OpenDesk = Callable[[], AbstractAsyncContextManager[Desk]]


@pytest.fixture
def open_desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> OpenDesk:
    home, folder = tmp_path / "home", tmp_path / "manuscript"
    monkeypatch.setenv("PANREVIEW_HOME", str(home))
    monkeypatch.setenv("PANREVIEW_WRITE_ROOTS", str(folder))
    (home / "lineups").mkdir(parents=True)
    (home / "lineups" / "synthetic.yaml").write_text(LINEUP_YAML)
    folder.mkdir()
    (folder / "paper.md").write_text(TEXT)

    @asynccontextmanager
    async def opened() -> AsyncIterator[Desk]:
        manifests = [ReviewApp().manifest(), WriteApp().manifest()]
        ctx = await build_context(
            home, ScriptedLLM(default=review_respond), manifests=manifests, lineup="synthetic",
            parse_fn=parse,
        )  # fmt: skip
        app = create_app(ctx, [], token="t", cors_origins=[])
        try:
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1",
                    headers={"Authorization": "Bearer t"},
                ) as client:  # fmt: skip
                    desk = Desk(client, ctx, folder)
                    desk.agent("edits")
                    yield desk
        finally:
            await ctx.close()

    return opened
