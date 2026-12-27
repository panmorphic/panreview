"""A real Review run hands one weakness to Write, then a review checks the edit."""

from __future__ import annotations

import shutil
from pathlib import Path

from panreview.apps.review.jobs import LaunchRequest, launch
from panreview.apps.write.verify import _archive_latex_project
from panreview.sources.latex import parse_latex

from .conftest import PREFIX, OpenDesk

FIXTURES = Path(__file__).parents[2] / "fixtures" / "sources"


def test_a_check_reads_the_latex_project_with_the_edit(tmp_path: Path) -> None:
    workspace = tmp_path / "manuscript"
    shutil.copytree(FIXTURES / "latex_project", workspace)
    (workspace / ".private.tex").write_text("Private draft.")
    archive = tmp_path / "check.zip"
    edited = (workspace / "sections" / "design.tex").read_text() + "\nA new limitation.\n"

    _archive_latex_project(workspace, "main.tex", archive, {"sections/design.tex": edited})
    segments, info = parse_latex(archive.name, path=str(archive))

    assert "sections/design.tex" in info["files"] and info["unresolved_inputs"] == []
    assert any("A new limitation." in segment.text for segment in segments)
    assert ".private.tex" not in info["files"]


async def test_review_write_verify_loop(open_desk: OpenDesk) -> None:
    async with open_desk() as desk:
        desk.paper.write_bytes((FIXTURES / "synthetic_systems_paper.md").read_bytes())
        source = await desk.ctx.sources.ingest_file(desk.paper)
        first = await launch(desk.ctx, LaunchRequest(
            source_ids=[source.source_id], program_id="self_check"
        ))  # fmt: skip
        await desk.ctx.runs.executor.wait(first.run_id)
        found = await desk.client.get(f"{PREFIX}/reviews/{first.run_id}/weaknesses")
        assert found.status_code == 200, found.text
        weakness = found.json()[0]
        session_id = await desk.session(origin_review_run_id=first.run_id)
        handoff = {"session_id": session_id, "run_id": first.run_id,
                   "weakness_ids": [weakness["event_id"]]}  # fmt: skip
        preview = (await desk.client.post(f"{PREFIX}/from-review/preview", json=handoff)).json()
        assert preview["source_match"] is True
        assert weakness["text"] in preview["task_prompt"]
        assert weakness["quotes"][0] in preview["task_prompt"]
        sent = await desk.client.post(
            f"{PREFIX}/from-review", json=handoff | {"route": "fake/large"}
        )
        assert sent.status_code == 202, sent.text
        turn = await desk.settled(sent.json()["turn_id"])
        checked = await desk.client.post(f"{PREFIX}/turns/{turn['turn_id']}/verify", json={})
        assert checked.status_code == 202, checked.text
        link = checked.json()
        assert link["source_id"] != source.source_id
        await desk.ctx.runs.executor.wait(link["review_run_id"])
        run = await desk.ctx.store.runs.get(link["review_run_id"])
        assert run is not None and run.status == "completed"
        records = await desk.client.get(f"{PREFIX}/sessions/{session_id}/verifications")
        assert records.json() == [link]
