"""Write sessions, Review handoff, durable live stream, and re-review."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from panreview.apps.write.bridge import Weakness, build_task, weaknesses
from panreview.apps.write.models import (
    BrowseResult,
    CreateSession,
    CreateTurn,
    DiffView,
    FromReview,
    Session,
    SessionSummary,
    SetVerdict,
    StreamEnd,
    Turn,
    Verification,
    VerifyRequest,
    WriteEvent,
)
from panreview.apps.write.service import WriteService
from panreview.apps.write.verify import verify
from panreview.apps.write.workspace import browse, validate_workspace
from panreview.sdk import Conflict, KernelContext


class ReviewPreview(BaseModel):
    run_id: str
    active_file: str
    selected_weakness_ids: list[str]
    task_prompt: str
    weaknesses: list[Weakness]
    source_match: bool | None
    review_source_ids: list[str]


class PreviewRequest(BaseModel):
    session_id: str
    run_id: str
    weakness_ids: list[str] = Field(min_length=1, max_length=20)


async def _preview(service: WriteService, body: PreviewRequest) -> ReviewPreview:
    session = await service.store.session(body.session_id)
    if session.origin_review_run_id and session.origin_review_run_id != body.run_id:
        raise Conflict("this session belongs to a different Review run")
    available = await weaknesses(service.ctx, body.run_id)
    task = build_task(session.active_file, available, body.weakness_ids)
    source_ids = (await service.ctx.runs.state(body.run_id)).spec.sources
    hashes = [(await service.ctx.sources.get(sid)).content_hash for sid in source_ids]
    _, active = validate_workspace(session.workspace_path, session.active_file)
    data = await asyncio.to_thread(active.read_bytes)
    source_match = hashlib.sha256(data).hexdigest() in hashes if hashes else None
    return ReviewPreview(
        run_id=body.run_id,
        active_file=session.active_file,
        selected_weakness_ids=body.weakness_ids,
        task_prompt=task,
        weaknesses=[w for w in available if w.event_id in body.weakness_ids],
        source_match=source_match,
        review_source_ids=source_ids,
    )


def write_router(ctx: KernelContext, service: WriteService) -> APIRouter:
    router = APIRouter()

    @router.get("/browse")
    async def list_workspace(path: str | None = None) -> BrowseResult:
        return await asyncio.to_thread(browse, path)

    @router.post("/sessions", status_code=201)
    async def create_session(body: CreateSession) -> Session:
        return await service.create_session(
            body.workspace_path, body.active_file, body.origin_review_run_id
        )

    @router.get("/sessions")
    async def list_sessions(limit: int = Query(100, ge=1, le=1000)) -> list[Session]:
        return await service.store.sessions(limit)

    @router.get("/sessions/summary")
    async def list_session_summaries(
        limit: int = Query(100, ge=1, le=1000),
    ) -> list[SessionSummary]:
        return await service.store.summaries(limit)

    @router.get("/sessions/{session_id}")
    async def get_session(session_id: str) -> Session:
        return await service.store.session(session_id)

    @router.get("/sessions/{session_id}/turns")
    async def list_turns(session_id: str) -> list[Turn]:
        return await service.store.turns(session_id)

    @router.get("/sessions/{session_id}/verifications")
    async def list_verifications(session_id: str) -> list[Verification]:
        return await service.store.verifications(session_id)

    @router.get("/reviews/{run_id}/weaknesses")
    async def get_weaknesses(run_id: str) -> list[Weakness]:
        return await weaknesses(ctx, run_id)

    @router.post("/from-review/preview")
    async def preview(body: PreviewRequest) -> ReviewPreview:
        return await _preview(service, body)

    @router.post("/from-review", status_code=202)
    async def from_review(body: FromReview) -> Turn:
        data = await _preview(service, PreviewRequest.model_validate(body.model_dump()))
        await service.store.set_origin_review(body.session_id, body.run_id)
        return await service.submit(
            body.session_id, data.task_prompt, body.route, body.weakness_ids
        )

    @router.post("/turns", status_code=202)
    async def create_turn(body: CreateTurn) -> Turn:
        return await service.submit(body.session_id, body.task, body.route)

    @router.get("/turns/{turn_id}")
    async def get_turn(turn_id: str) -> Turn:
        return await service.store.turn(turn_id)

    @router.get("/turns/{turn_id}/events")
    async def get_events(turn_id: str, after: int = Query(0, ge=0)) -> list[WriteEvent]:
        await service.store.turn(turn_id)
        return await service.store.events(turn_id, after)

    @router.get("/turns/{turn_id}/diff")
    async def get_diff(turn_id: str) -> DiffView:
        turn = await service.store.turn(turn_id)
        return DiffView(turn_id=turn_id, changed_files=turn.changed_files, diff_text=turn.diff_text)

    @router.get(
        "/turns/{turn_id}/stream",
        responses={
            200: {"content": {"text/event-stream": {"schema": WriteEvent.model_json_schema()}}}
        },
    )
    async def stream(turn_id: str, after: int = Query(0, ge=0)) -> StreamingResponse:
        await service.store.turn(turn_id)

        async def events() -> AsyncIterator[str]:
            cursor = after
            while True:
                batch = await service.store.events(turn_id, cursor)
                for item in batch:
                    cursor = item.event_id
                    data = item.model_dump_json()
                    yield f"id: {cursor}\nevent: update\ndata: {data}\n\n"
                turn = await service.store.turn(turn_id)
                if turn.status in ("completed", "failed", "cancelled") and not batch:
                    end = StreamEnd(turn_id=turn_id, status=turn.status)
                    yield f"event: end\ndata: {end.model_dump_json()}\n\n"
                    return
                await asyncio.sleep(0.25)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @router.put("/turns/{turn_id}/verdict")
    async def set_verdict(turn_id: str, body: SetVerdict) -> Turn:
        return await service.decide(turn_id, body.verdict)

    @router.post("/turns/{turn_id}/cancel")
    async def cancel(turn_id: str) -> Turn:
        return await service.cancel(turn_id)

    @router.post("/turns/{turn_id}/verify", status_code=202)
    async def verify_turn(turn_id: str, body: VerifyRequest) -> Verification:
        return await verify(ctx, turn_id, body.program_id)

    return router
