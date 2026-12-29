"""Workspace, membership, and non-production dev-token routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from axiara.api.schemas import DevTokenRequest, MembershipCreateRequest, WorkspaceCreateRequest
from axiara.auth.dependencies import TenantContext, get_current_principal, get_tenant_context
from axiara.auth.oidc import mint_dev_token
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.core.errors import AuthenticationError, ConflictError
from axiara.core.types import Principal, Role
from axiara.db.models import Membership, PrivacyPolicy, Workspace
from axiara.db.rls import set_actor_only_context, set_tenant_context
from axiara.db.session import get_db
from axiara.trace.audit import log_audit_event

router = APIRouter(prefix="/v1", tags=["workspaces & auth"])


@router.post("/auth/dev-token")
def create_dev_token(
    body: DevTokenRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Mint a dev HS256 JWT (strictly disabled in production)."""
    if settings.is_production or not settings.enable_dev_auth:
        raise AuthenticationError("DEV_AUTH_DISABLED", "Dev token endpoint is disabled")
    token = mint_dev_token(
        settings=settings,
        user_id=body.user_id,
        email=body.email,
        display_name=body.display_name,
    )
    return {"access_token": token, "token_type": "bearer"}


@router.post("/workspaces", status_code=status.HTTP_201_CREATED)
def create_workspace(
    body: WorkspaceCreateRequest,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    set_actor_only_context(db, principal.user_id)
    ws = Workspace(slug=body.slug, name=body.name.strip(), created_by=principal.user_id)
    db.add(ws)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("WORKSPACE_SLUG_EXISTS", "Workspace slug already exists") from exc

    set_tenant_context(db, ws.id, principal.user_id)
    membership = Membership(
        tenant_id=ws.id,
        user_id=principal.user_id,
        email=principal.email,
        role=Role.OWNER.value,
    )
    db.add(membership)
    # Create default-deny PrivacyPolicy v1 for every new workspace!
    db.add(
        PrivacyPolicy(
            tenant_id=ws.id,
            version=1,
            allow_external_inference=False,
            allowed_classifications=["public"],
            allow_exact_math_coefficients=False,
            allow_abstract_sql_schema=False,
            retention_days=365,
            updated_by=principal.user_id,
        )
    )
    log_audit_event(
        db,
        tenant_id=ws.id,
        actor_id=principal.user_id,
        action="workspace.created",
        resource_type="workspace",
        resource_id=str(ws.id),
        metadata={"role": Role.OWNER.value},
    )
    payload: dict[str, object] = {
        "id": str(ws.id),
        "slug": ws.slug,
        "name": ws.name,
        "role": Role.OWNER.value,
        "created_at": ws.created_at.isoformat(),
    }
    db.commit()
    return payload


@router.get("/workspaces")
def list_workspaces(
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    set_actor_only_context(db, principal.user_id)
    rows = db.execute(
        select(Workspace, Membership.role)
        .join(Membership, Membership.tenant_id == Workspace.id)
        .where(Membership.user_id == principal.user_id)
        .order_by(Workspace.created_at.desc())
    ).all()
    return {
        "workspaces": [
            {
                "id": str(ws.id),
                "slug": ws.slug,
                "name": ws.name,
                "role": role,
                "created_at": ws.created_at.isoformat(),
            }
            for ws, role in rows
        ]
    }


@router.post("/workspaces/{workspace_id}/memberships", status_code=status.HTTP_201_CREATED)
def add_membership(
    workspace_id: UUID,
    body: MembershipCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if workspace_id != ctx.tenant_id:
        raise ConflictError("WORKSPACE_ID_MISMATCH", "Path workspace_id does not match X-Workspace-Id")
    require_permission(ctx.role, Permission.MEMBERSHIP_MANAGE)
    existing = db.execute(
        select(Membership).where(
            Membership.tenant_id == ctx.tenant_id,
            Membership.user_id == body.user_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.role == Role.OWNER.value and ctx.role != Role.OWNER:
            raise ConflictError("CANNOT_MODIFY_OWNER", "Only a workspace owner may modify an owner membership")
        existing.role = body.role
        existing.email = body.email
        m = existing
    else:
        m = Membership(
            tenant_id=ctx.tenant_id,
            user_id=body.user_id,
            email=body.email,
            role=body.role,
        )
        db.add(m)
    db.flush()
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="membership.upserted",
        resource_type="membership",
        resource_id=str(m.id),
        correlation_id=ctx.correlation_id,
        metadata={"role": m.role},
    )
    payload: dict[str, object] = {"id": str(m.id), "tenant_id": str(m.tenant_id), "user_id": m.user_id, "role": m.role}
    db.commit()
    return payload
