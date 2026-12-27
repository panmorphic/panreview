"""All Write SQL stays inside its app namespace."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from panreview.apps.write.models import (
    Locality,
    Session,
    SessionSummary,
    Turn,
    TurnBrief,
    Verdict,
    Verification,
    WriteEvent,
    WriteStatus,
)
from panreview.apps.write.workspace import Edits, diff
from panreview.sdk import Conflict, KernelContext, NotFound, now_iso

LIVE = ("pending", "running")


def _edits(row: Any) -> Edits:
    return {name: (old, new) for name, (old, new) in json.loads(row["edits"]).items()}


def _turn(row: Any) -> Turn:
    data = dict(row)
    edits = _edits(data)
    del data["edits"], data["changed"]
    return Turn.model_validate(
        {
            **data,
            "weakness_ids": json.loads(data["weakness_ids"]),
            "changed_files": list(edits),
            "diff_text": diff(edits),
        }
    )


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:24]}"


class WriteStore:
    def __init__(self, ctx: KernelContext) -> None:
        self.ctx = ctx
        self.tables = ctx.store.app("write")

    async def create_session(
        self, workspace_path: str, active_file: str, origin_review_run_id: str | None
    ) -> Session:
        now = now_iso()
        session = Session(
            session_id=new_id("ws"),
            workspace_path=workspace_path,
            active_file=active_file,
            origin_review_run_id=origin_review_run_id,
            created_at=now,
            updated_at=now,
        )
        async with self.ctx.store.tx() as tx:
            await self.tables.execute(
                tx,
                "INSERT INTO app_write_sessions VALUES (?,?,?,?,?,?)",
                (
                    session.session_id,
                    session.workspace_path,
                    session.active_file,
                    session.origin_review_run_id,
                    now,
                    now,
                ),
            )
        return session

    async def session(self, session_id: str) -> Session:
        row = await self.tables.fetchone(
            "SELECT * FROM app_write_sessions WHERE session_id = ?", (session_id,)
        )
        if row is None:
            raise NotFound(f"no write session {session_id!r}")
        return Session.model_validate(dict(row))

    async def sessions(self, limit: int = 100) -> list[Session]:
        rows = await self.tables.fetchall(
            "SELECT * FROM app_write_sessions ORDER BY created_at DESC LIMIT ?", (limit,)
        )
        return [Session.model_validate(dict(row)) for row in rows]

    async def summaries(self, limit: int = 100) -> list[SessionSummary]:
        """The newest sessions with where their turns stand, in two reads."""
        sessions = await self.sessions(limit)
        rows = await self.tables.fetchall(
            "SELECT turn_id,session_id,status,changed,verdict,error,created_at,completed_at "
            "FROM app_write_turns WHERE session_id IN (SELECT session_id FROM "
            "app_write_sessions ORDER BY created_at DESC LIMIT ?) ORDER BY created_at, turn_id",
            (limit,),
        )
        briefs: dict[str, list[TurnBrief]] = {}
        for row in rows:
            briefs.setdefault(row["session_id"], []).append(
                TurnBrief(
                    turn_id=row["turn_id"],
                    status=row["status"],
                    changed=row["changed"],
                    verdict=row["verdict"],
                    error=row["error"],
                    created_at=row["created_at"],
                    completed_at=row["completed_at"],
                )
            )
        out = []
        for session in sessions:
            turns = briefs.get(session.session_id, [])
            edits = [t for t in turns if t.status not in LIVE and t.changed]
            out.append(
                SessionSummary(
                    **session.model_dump(),
                    turns=len(turns),
                    edits=len(edits),
                    waiting=sum(1 for t in edits if t.verdict is None),
                    latest=turns[-1] if turns else None,
                    active=next((t for t in reversed(turns) if t.status in LIVE), None),
                )
            )
        return out

    async def set_agent_session(self, turn_id: str, agent_session_id: str) -> None:
        """Recorded as the agent opens it, so a stopped turn can still be continued."""
        async with self.ctx.store.tx() as tx:
            await self.tables.execute(
                tx,
                "UPDATE app_write_turns SET agent_session_id = ? WHERE turn_id = ?",
                (agent_session_id, turn_id),
            )

    async def last_agent_session(self, session_id: str, agent: str) -> str | None:
        """The agent's own session behind this one, which its next turn continues."""
        row = await self.tables.fetchone(
            "SELECT agent_session_id FROM app_write_turns WHERE session_id = ? AND agent = ? "
            "AND agent_session_id IS NOT NULL ORDER BY created_at DESC LIMIT 1",
            (session_id, agent),
        )
        return str(row["agent_session_id"]) if row is not None else None

    async def set_origin_review(self, session_id: str, run_id: str) -> None:
        async with self.ctx.store.tx() as tx:
            updated = await self.tables.execute(
                tx,
                "UPDATE app_write_sessions SET origin_review_run_id=?, updated_at=? "
                "WHERE session_id=? AND origin_review_run_id IS NULL",
                (run_id, now_iso(), session_id),
            )
        if not updated and (await self.session(session_id)).origin_review_run_id != run_id:
            raise Conflict("this session belongs to a different Review run")

    async def create_turn(
        self, session_id: str, task_prompt: str, weakness_ids: list[str], *,
        route: str, agent: str, locality: Locality,
    ) -> Turn:  # fmt: skip
        turn = Turn(
            turn_id=new_id("wt"), session_id=session_id, task_prompt=task_prompt,
            weakness_ids=weakness_ids, status="pending", created_at=now_iso(),
            route=route, agent=agent, model_locality=locality,
        )  # fmt: skip
        try:
            async with self.ctx.store.tx() as tx:
                await self.tables.execute(
                    tx, "INSERT INTO app_write_turns (turn_id,session_id,task_prompt,"
                    "weakness_ids,status,created_at,route,agent,model_locality) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (turn.turn_id, session_id, task_prompt, json.dumps(weakness_ids),
                     "pending", turn.created_at, route, agent, locality),
                )  # fmt: skip
        except sqlite3.IntegrityError as exc:
            raise Conflict("a turn is already at work in this session") from exc
        return turn

    async def _row(self, turn_id: str) -> Any:
        row = await self.tables.fetchone(
            "SELECT * FROM app_write_turns WHERE turn_id = ?", (turn_id,)
        )
        if row is None:
            raise NotFound(f"no write turn {turn_id!r}")
        return row

    async def turn(self, turn_id: str) -> Turn:
        return _turn(await self._row(turn_id))

    async def edits(self, turn_id: str) -> Edits:
        return _edits(await self._row(turn_id))

    async def turns(self, session_id: str) -> list[Turn]:
        await self.session(session_id)
        rows = await self.tables.fetchall(
            "SELECT * FROM app_write_turns WHERE session_id = ? ORDER BY created_at DESC",
            (session_id,),
        )
        return [_turn(row) for row in rows]

    async def update_turn(
        self, turn_id: str, status: WriteStatus, *, outcome: str | None = None,
        edits: Edits | None = None, error: str | None = None,
    ) -> bool:  # fmt: skip
        """Move an unsettled turn on. False when it was settled already."""
        completed = None if status in LIVE else now_iso()
        async with self.ctx.store.tx() as tx:
            changed = await self.tables.execute(
                tx, "UPDATE app_write_turns SET status=?,outcome=?,edits=?,changed=?,error=?,"
                "completed_at=? "
                "WHERE turn_id=? AND status IN ('pending','running')",
                (status, outcome, json.dumps(edits or {}, ensure_ascii=False),
                 len(edits or {}), error, completed, turn_id),
            )  # fmt: skip
        return changed == 1

    async def set_verdict(self, turn_id: str, verdict: Verdict | None) -> Turn:
        async with self.ctx.store.tx() as tx:
            await self.tables.execute(
                tx,
                "UPDATE app_write_turns SET verdict=?, verdict_at=? WHERE turn_id=?",
                (verdict, now_iso() if verdict else None, turn_id),
            )
        return await self.turn(turn_id)

    async def event(self, turn_id: str, body: dict[str, Any]) -> None:
        async with self.ctx.store.tx() as tx:
            await self.tables.execute(
                tx,
                "INSERT INTO app_write_events (turn_id,body,created_at) VALUES (?,?,?)",
                (turn_id, json.dumps(body, ensure_ascii=False), now_iso()),
            )

    async def events(self, turn_id: str, after: int = 0) -> list[WriteEvent]:
        rows = await self.tables.fetchall(
            "SELECT * FROM app_write_events WHERE turn_id=? AND event_id>? "
            "ORDER BY event_id LIMIT 200",
            (turn_id, after),
        )
        return [
            WriteEvent(
                event_id=row["event_id"],
                turn_id=row["turn_id"],
                body=json.loads(row["body"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    async def fail_interrupted(self) -> None:
        """Settle the turns a stopped server left open. Their agents ended with it."""
        rows = await self.tables.fetchall(
            "SELECT turn_id FROM app_write_turns WHERE status IN ('pending','running')"
        )
        for row in rows:
            await self.update_turn(
                row["turn_id"], "failed", error="the server stopped during this turn"
            )
            await self.event(row["turn_id"], {"type": "write_status", "status": "failed"})

    async def add_verification(
        self,
        session_id: str,
        turn_id: str,
        source_id: str,
        review_job_id: str,
        review_run_id: str,
    ) -> Verification:
        record = Verification(
            verification_id=new_id("wv"),
            session_id=session_id,
            turn_id=turn_id,
            source_id=source_id,
            review_job_id=review_job_id,
            review_run_id=review_run_id,
            created_at=now_iso(),
        )
        async with self.ctx.store.tx() as tx:
            await self.tables.execute(
                tx,
                "INSERT INTO app_write_verifications VALUES (?,?,?,?,?,?,?)",
                (
                    record.verification_id,
                    record.session_id,
                    record.turn_id,
                    record.source_id,
                    record.review_job_id,
                    record.review_run_id,
                    record.created_at,
                ),
            )
        return record

    async def verifications(self, session_id: str) -> list[Verification]:
        await self.session(session_id)
        rows = await self.tables.fetchall(
            "SELECT * FROM app_write_verifications WHERE session_id=? ORDER BY created_at DESC",
            (session_id,),
        )
        return [Verification.model_validate(dict(row)) for row in rows]
