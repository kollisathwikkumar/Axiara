"""Transactional outbox writer and relay into monotonic per-run `run_events`."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.db.models import OutboxEvent, Run, RunEvent

logger = logging.getLogger("axiara.workflow.outbox")


def enqueue_outbox_event(
    db: Session,
    *,
    tenant_id: UUID,
    run_id: UUID,
    event_type: str,
    safe_payload: dict[str, Any],
) -> OutboxEvent:
    """Write outbox event in the SAME DB transaction as state mutation."""
    evt = OutboxEvent(
        tenant_id=tenant_id,
        run_id=run_id,
        event_type=event_type,
        safe_payload=safe_payload,
    )
    db.add(evt)
    db.flush()
    return evt


def relay_outbox_events(
    db: Session,
    *,
    tenant_id: UUID,
    run_id: UUID | None = None,
    limit: int = 100,
) -> int:
    """Relay unpublished outbox rows into `run_events` with deterministic ordering and deadlock-free locking."""
    stmt = select(OutboxEvent).where(
        OutboxEvent.tenant_id == tenant_id,
        OutboxEvent.published_at.is_(None),
    )
    if run_id is not None:
        stmt = stmt.where(OutboxEvent.run_id == run_id)
    pending = (
        db.execute(
            stmt.order_by(OutboxEvent.created_at.asc(), OutboxEvent.id.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    if not pending:
        return 0

    # Lock target Run rows in sorted UUID order to prevent AB-BA deadlocks across concurrent relays!
    target_run_ids = sorted({evt.run_id for evt in pending})
    locked_runs = {
        r.id: r
        for r in db.execute(
            select(Run)
            .where(Run.tenant_id == tenant_id, Run.id.in_(target_run_ids))
            .order_by(Run.id.asc())
            .with_for_update()
        )
        .scalars()
        .all()
    }

    relayed = 0
    now = datetime.now(UTC)
    for outbox_evt in pending:
        run = locked_runs.get(outbox_evt.run_id)
        if run is None:
            logger.warning("Skipping orphaned outbox event id=%s missing run_id=%s", outbox_evt.id, outbox_evt.run_id)
            outbox_evt.published_at = now
            continue
        seq = int(run.next_event_seq)
        run.next_event_seq = seq + 1
        db.add(
            RunEvent(
                tenant_id=tenant_id,
                run_id=run.id,
                sequence=seq,
                event_type=outbox_evt.event_type,
                safe_payload=outbox_evt.safe_payload,
            )
        )
        outbox_evt.published_at = now
        relayed += 1

    db.flush()
    return relayed
