"""Authenticated SSE event stream with durable monotonic sequence IDs and Last-Event-ID replay."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.core.errors import NotFoundError, ValidationError
from axiara.db.models import Run, RunEvent
from axiara.db.session import get_db

router = APIRouter(prefix="/v1", tags=["events"])


def _format_sse(event_id: int, event_type: str, payload: dict[str, object]) -> str:
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return f"id: {event_id}\nevent: {event_type}\ndata: {data}\n\n"


@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: UUID,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    after_seq: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Replay durable safe events from `run_events` (releases DB session before streaming)."""
    require_permission(ctx.role, Permission.RUN_READ)
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != ctx.tenant_id:
        raise NotFoundError("RUN_NOT_FOUND", "Run not found")

    cursor = after_seq
    if last_event_id is not None:
        try:
            parsed_id = int(last_event_id.strip())
            if parsed_id < 0:
                raise ValueError("negative")
            cursor = max(cursor, parsed_id)
        except ValueError as exc:
            raise ValidationError("INVALID_LAST_EVENT_ID", "Last-Event-ID must be a non-negative integer") from exc

    rows = (
        db.execute(
            select(RunEvent.sequence, RunEvent.event_type, RunEvent.safe_payload)
            .where(
                RunEvent.tenant_id == ctx.tenant_id,
                RunEvent.run_id == run.id,
                RunEvent.sequence > cursor,
            )
            .order_by(RunEvent.sequence.asc())
            .limit(500)
        )
        .all()
    )
    # Materialize plain tuples and end DB transaction BEFORE starting streaming response
    materialized: list[tuple[int, str, dict[str, object]]] = [
        (int(seq), str(etype), dict(payload or {})) for seq, etype, payload in rows
    ]
    db.commit()

    async def _gen() -> AsyncGenerator[str, None]:
        for seq, etype, payload in materialized:
            yield _format_sse(seq, etype, payload)
        yield ": heartbeat\n\n"

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
