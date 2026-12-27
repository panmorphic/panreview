"""A turn from the task to your file: nothing reaches it until you keep the edit."""

from __future__ import annotations

import asyncio

from .conftest import PREFIX, TEXT, OpenDesk


async def test_an_edit_waits_in_the_draft_until_it_is_kept(open_desk: OpenDesk) -> None:
    async with open_desk() as desk:
        (desk.folder / "secret.pdf").write_bytes(b"%PDF")
        session_id = await desk.session()
        turn = await desk.settled((await desk.ask(session_id, "Add this line."))["turn_id"])
        assert (turn["status"], turn["outcome"]) == ("completed", "completed"), turn
        assert (turn["agent"], turn["model_locality"]) == ("Fake", "cloud")
        assert turn["changed_files"] == ["paper.md"] and "+Add this line." in turn["diff_text"]
        assert desk.paper.read_text() == TEXT
        draft = desk.ctx.home / "write" / session_id
        assert [p.name for p in draft.iterdir()] == ["paper.md"]

        # Inside its draft the agent may edit; writing elsewhere and running commands is refused.
        events = (await desk.client.get(f"{PREFIX}/turns/{turn['turn_id']}/events")).json()
        bodies = [e["body"] for e in events]
        assert [b["title"] for b in bodies if b["type"] == "refused"] == ["Edit ../notes", "id"]
        assert [b["text"] for b in bodies if b["type"] == "said"] == ["On it."]
        done = [b for b in bodies if b["type"] == "tool" and b["status"] == "completed"]
        assert [(b["kind"], b["paths"]) for b in done] == [("edit", ["paper.md"])]
        stream = await desk.client.get(f"{PREFIX}/turns/{turn['turn_id']}/stream")
        assert "event: end" in stream.text

        assert (await desk.decide(turn["turn_id"], "kept")).json()["verdict"] == "kept"
        assert desk.paper.read_text() == TEXT + "Add this line.\n"
        # An edit of yours elsewhere in the file survives taking the kept one back.
        desk.paper.write_text(desk.paper.read_text().replace("Intro.", "My intro."))
        assert (await desk.decide(turn["turn_id"], None)).json()["verdict"] is None
        assert desk.paper.read_text() == TEXT.replace("Intro.", "My intro.")
        assert (await desk.decide(turn["turn_id"], "set_aside")).status_code == 200
        assert "Add this line." not in desk.paper.read_text()

        # The lines it touches have changed since: nothing is written.
        desk.paper.write_text(TEXT.replace("End.", "The end."))
        moved = await desk.decide(turn["turn_id"], "kept")
        assert moved.status_code == 409 and "Ask again" in moved.json()["detail"]
        assert desk.paper.read_text() == TEXT.replace("End.", "The end.")


async def test_one_turn_at_a_time_and_a_stopped_one_keeps_what_it_wrote(
    open_desk: OpenDesk,
) -> None:
    async with open_desk() as desk:
        desk.agent("hangs")
        session_id = await desk.session()
        turn = await desk.ask(session_id, "A slow pass.")
        turn_id = turn["turn_id"]
        async with asyncio.timeout(15):
            url = f"{PREFIX}/turns/{turn_id}/events"
            while '"completed"' not in (await desk.client.get(url)).text:
                await asyncio.sleep(0.02)
        second = await desk.client.post(f"{PREFIX}/turns", json={
            "session_id": session_id, "task": "Another.", "route": "fake/large",
        })  # fmt: skip
        assert second.status_code == 409
        assert (await desk.decide(turn_id, "kept")).status_code == 409
        [row] = (await desk.client.get(f"{PREFIX}/sessions/summary")).json()
        assert row["active"]["turn_id"] == turn_id and row["waiting"] == 0
        stopped = (await desk.client.post(f"{PREFIX}/turns/{turn_id}/cancel")).json()
        assert stopped["status"] == "cancelled" and "+A slow pass." in stopped["diff_text"]
        assert stopped["agent_session_id"] == "s1"
        [row] = (await desk.client.get(f"{PREFIX}/sessions/summary")).json()
        assert row["active"] is None and row["waiting"] == 1
        assert desk.paper.read_text() == TEXT


async def test_what_cannot_run_is_said(open_desk: OpenDesk) -> None:
    async with open_desk() as desk:
        session_id = await desk.session()
        for route, said in (("local/model", "not a coding agent"), ("codex/x", "Codex")):
            if route == "codex/x":
                desk.ctx.models.agents["codex"].agent.__dict__["program"] = "no-such-program"
            refused = await desk.client.post(f"{PREFIX}/turns", json={
                "session_id": session_id, "task": "Edit.", "route": route,
            })  # fmt: skip
            assert refused.status_code in (422, 503) and said in refused.json()["detail"]
        desk.agent("signed_out")
        turn = await desk.settled((await desk.ask(session_id, "Edit."))["turn_id"])
        assert turn["status"] == "failed" and "is not signed in" in turn["error"]
        assert (await desk.decide(turn["turn_id"], "kept")).status_code == 409


async def test_a_restart_settles_the_turn_it_cut_off(open_desk: OpenDesk) -> None:
    async with open_desk() as desk:
        session_id = await desk.session()
        store = desk.ctx.app_state["write"].store
        turn = await store.create_turn(
            session_id, "Edit.", [], route="fake/large", agent="Fake", locality="cloud"
        )
        await store.fail_interrupted()
        after = await desk.settled(turn.turn_id)
        assert after["status"] == "failed" and "server stopped" in after["error"]
