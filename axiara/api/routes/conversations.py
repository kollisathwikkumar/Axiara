"""Persistent per-user, per-workspace conversation threads and history routes."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, status
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.core.errors import NotFoundError, ValidationError
from axiara.core.types import StrictModel
from axiara.db.models import Conversation, ConversationMessage
from axiara.db.rls import set_tenant_context
from axiara.db.session import get_db
from axiara.trace.audit import log_audit_event

router = APIRouter(prefix="/v1", tags=["conversations"])


def title_from_prompt(prompt: str) -> str:
    cleaned = re.sub(r"\s+", " ", (prompt or "")).strip()
    if not cleaned:
        return "New conversation"
    if len(cleaned) <= 64:
        return cleaned
    return cleaned[:63].rstrip() + "…"


def _extract_status(response_json: dict[str, Any] | None) -> str | None:
    if not response_json:
        return None
    st = response_json.get("status")
    if isinstance(st, str):
        return st
    outcome = response_json.get("outcome")
    if outcome == "chat":
        return "CHAT"
    if outcome == "needs_clarification":
        return "NEEDS_CLARIFICATION"
    return None


def ensure_conversation_for_ask(
    db: Session,
    *,
    tenant_id: UUID,
    user_id: str,
    requested_id: str | None,
    prompt: str,
) -> tuple[Conversation, bool]:
    """Resolve an existing conversation or prepare a new unsaved Conversation row."""
    if requested_id is not None and requested_id.strip():
        try:
            cid = UUID(requested_id.strip())
        except ValueError as exc:
            raise ValidationError("INVALID_CONVERSATION_ID", "conversation_id must be a valid UUID") from exc
        conv = db.execute(
            select(Conversation).where(
                Conversation.id == cid,
                Conversation.tenant_id == tenant_id,
                Conversation.user_id == user_id,
            )
        ).scalar_one_or_none()
        if conv is None:
            raise NotFoundError("CONVERSATION_NOT_FOUND", "Conversation not found")
        return conv, False

    conv = Conversation(
        id=uuid4(),
        tenant_id=tenant_id,
        user_id=user_id,
        title=title_from_prompt(prompt),
    )
    return conv, True


def save_conversation_turn(
    db: Session,
    *,
    tenant_id: UUID,
    user_id: str,
    conversation_id: UUID,
    conversation_title: str,
    created: bool,
    actor_id: str,
    correlation_id: str | None,
    prompt: str,
    attachment_name: str | None,
    response_body: dict[str, object],
) -> dict[str, object]:
    """Persist the user prompt + full Ask response atomically and attach conversation metadata."""
    # Re-bind transaction-local RLS context because _execute_ask may have committed earlier.
    set_tenant_context(db, tenant_id, actor_id)
    now = datetime.now(UTC)
    if created:
        db.add(
            Conversation(
                id=conversation_id,
                tenant_id=tenant_id,
                user_id=user_id,
                title=conversation_title,
                created_at=now,
                updated_at=now,
            )
        )
        db.flush()
        log_audit_event(
            db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="conversation.created",
            resource_type="conversation",
            resource_id=str(conversation_id),
            correlation_id=correlation_id,
            metadata={},
        )
    else:
        conv = db.execute(
            select(Conversation)
            .where(Conversation.id == conversation_id, Conversation.tenant_id == tenant_id, Conversation.user_id == user_id)
            .with_for_update()
        ).scalar_one_or_none()
        if conv is None:
            raise NotFoundError("CONVERSATION_NOT_FOUND", "Conversation not found")
        conv.updated_at = now

    max_seq = db.execute(
        select(func.coalesce(func.max(ConversationMessage.seq), 0)).where(
            ConversationMessage.tenant_id == tenant_id,
            ConversationMessage.conversation_id == conversation_id,
        )
    ).scalar_one()

    msg_id = uuid4()
    raw_run_id = response_body.get("run_id")
    run_uuid: UUID | None = None
    if isinstance(raw_run_id, str):
        try:
            run_uuid = UUID(raw_run_id)
        except ValueError:
            run_uuid = None

    enriched: dict[str, object] = {
        **response_body,
        "conversation_id": str(conversation_id),
        "conversation_title": conversation_title,
        "message_id": str(msg_id),
    }
    msg = ConversationMessage(
        id=msg_id,
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        seq=int(max_seq) + 1,
        prompt=prompt,
        attachment_name=attachment_name[:128] if attachment_name else None,
        run_id=run_uuid,
        response_json=dict(enriched),
        created_at=now,
    )
    db.add(msg)
    db.commit()
    return enriched


class ConversationCreateRequest(StrictModel):
    title: str | None = Field(default=None, max_length=120)


class ConversationRenameRequest(StrictModel):
    title: str = Field(min_length=1, max_length=120)


@router.get("/conversations")
def list_conversations(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    require_permission(ctx.role, Permission.RUN_READ)
    convs = db.execute(
        select(Conversation)
        .where(
            Conversation.tenant_id == ctx.tenant_id,
            Conversation.user_id == ctx.principal.user_id,
        )
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()
    if not convs:
        return {"conversations": []}

    conv_ids = [c.id for c in convs]
    counts = dict(
        db.execute(
            select(ConversationMessage.conversation_id, func.count(ConversationMessage.id))
            .where(
                ConversationMessage.tenant_id == ctx.tenant_id,
                ConversationMessage.conversation_id.in_(conv_ids),
            )
            .group_by(ConversationMessage.conversation_id)
        ).all()
    )
    # Fetch latest message per conversation for preview/status
    latest_subq = (
        select(
            ConversationMessage.conversation_id,
            func.max(ConversationMessage.seq).label("max_seq"),
        )
        .where(
            ConversationMessage.tenant_id == ctx.tenant_id,
            ConversationMessage.conversation_id.in_(conv_ids),
        )
        .group_by(ConversationMessage.conversation_id)
        .subquery()
    )
    latest_rows = {
        m.conversation_id: m
        for m in db.execute(
            select(ConversationMessage).join(
                latest_subq,
                (ConversationMessage.conversation_id == latest_subq.c.conversation_id)
                & (ConversationMessage.seq == latest_subq.c.max_seq),
            )
        )
        .scalars()
        .all()
    }
    out: list[dict[str, object]] = []
    for c in convs:
        last_msg = latest_rows.get(c.id)
        out.append(
            {
                "id": str(c.id),
                "title": c.title,
                "message_count": int(counts.get(c.id, 0)),
                "last_status": _extract_status(last_msg.response_json if last_msg else None),
                "last_preview": title_from_prompt(last_msg.prompt) if last_msg else "",
                "created_at": c.created_at.isoformat(),
                "updated_at": c.updated_at.isoformat(),
            }
        )
    return {"conversations": out}


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(
    body: ConversationCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_CREATE)
    title = title_from_prompt(body.title) if (body.title and body.title.strip()) else "New conversation"
    now = datetime.now(UTC)
    conv = Conversation(
        id=uuid4(),
        tenant_id=ctx.tenant_id,
        user_id=ctx.principal.user_id,
        title=title,
        created_at=now,
        updated_at=now,
    )
    db.add(conv)
    db.flush()
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="conversation.created",
        resource_type="conversation",
        resource_id=str(conv.id),
        correlation_id=ctx.correlation_id,
        metadata={},
    )
    db.commit()
    return {
        "id": str(conv.id),
        "title": conv.title,
        "message_count": 0,
        "last_status": None,
        "last_preview": "",
        "created_at": conv.created_at.isoformat(),
        "updated_at": conv.updated_at.isoformat(),
    }


@router.get("/conversations/{conversation_id}")
def get_conversation(
    conversation_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_READ)
    conv = db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == ctx.tenant_id,
            Conversation.user_id == ctx.principal.user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("CONVERSATION_NOT_FOUND", "Conversation not found")
    msgs = db.execute(
        select(ConversationMessage)
        .where(
            ConversationMessage.tenant_id == ctx.tenant_id,
            ConversationMessage.conversation_id == conv.id,
        )
        .order_by(ConversationMessage.seq.asc())
        .limit(200)
    ).scalars().all()
    return {
        "id": str(conv.id),
        "title": conv.title,
        "created_at": conv.created_at.isoformat(),
        "updated_at": conv.updated_at.isoformat(),
        "messages": [
            {
                "id": str(m.id),
                "seq": m.seq,
                "prompt": m.prompt,
                "attachment_name": m.attachment_name,
                "run_id": str(m.run_id) if m.run_id else None,
                "response": m.response_json,
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
    }


@router.patch("/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: UUID,
    body: ConversationRenameRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_CREATE)
    cleaned = re.sub(r"\s+", " ", body.title).strip()
    if not cleaned:
        raise ValidationError("INVALID_CONVERSATION_TITLE", "Conversation title cannot be empty")
    conv = db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == ctx.tenant_id,
            Conversation.user_id == ctx.principal.user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("CONVERSATION_NOT_FOUND", "Conversation not found")
    conv.title = cleaned[:120]
    conv.updated_at = datetime.now(UTC)
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="conversation.renamed",
        resource_type="conversation",
        resource_id=str(conv.id),
        correlation_id=ctx.correlation_id,
        metadata={},
    )
    db.commit()
    return {
        "id": str(conv.id),
        "title": conv.title,
        "created_at": conv.created_at.isoformat(),
        "updated_at": conv.updated_at.isoformat(),
    }


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_CREATE)
    conv = db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == ctx.tenant_id,
            Conversation.user_id == ctx.principal.user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("CONVERSATION_NOT_FOUND", "Conversation not found")
    db.delete(conv)
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="conversation.deleted",
        resource_type="conversation",
        resource_id=str(conversation_id),
        correlation_id=ctx.correlation_id,
        metadata={},
    )
    db.commit()
    return {"deleted": True, "id": str(conversation_id)}
