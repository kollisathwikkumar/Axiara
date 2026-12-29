"""Transaction-local PostgreSQL Row-Level Security (RLS) context helpers."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


def set_tenant_context(session: Session, tenant_id: UUID, actor_id: str | None = None) -> None:
    """Bind tenant_id (and optional actor_id) transaction-locally for RLS policies.

    Uses `set_config(..., is_local => true)` so pooled connections NEVER leak context
    across transactions.
    """
    session.execute(
        text("SELECT set_config('app.tenant_id', :tid, true)"),
        {"tid": str(tenant_id)},
    )
    if actor_id is not None:
        session.execute(
            text("SELECT set_config('app.actor_id', :aid, true)"),
            {"aid": actor_id},
        )


def set_actor_only_context(session: Session, actor_id: str) -> None:
    """Bind only actor_id transaction-locally (used for listing a user's memberships)."""
    session.execute(
        text("SELECT set_config('app.tenant_id', '', true)"),
    )
    session.execute(
        text("SELECT set_config('app.actor_id', :aid, true)"),
        {"aid": actor_id},
    )


def clear_tenant_context(session: Session) -> None:
    session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
    session.execute(text("SELECT set_config('app.actor_id', '', true)"))
