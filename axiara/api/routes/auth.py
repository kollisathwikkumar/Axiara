"""Workspace, membership, and non-production dev-token routes."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from axiara.api.schemas import (
    DevTokenRequest,
    MembershipCreateRequest,
    OwnerTransferRequest,
    WorkspaceCreateRequest,
)
from axiara.auth.dependencies import TenantContext, get_current_principal, get_tenant_context
from axiara.auth.oidc import mint_dev_token
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.core.errors import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from axiara.core.types import Principal, Role
from axiara.db.models import Membership, PrivacyPolicy, Workspace
from axiara.db.rls import set_actor_only_context, set_tenant_context
from axiara.db.session import get_db
from axiara.trace.audit import log_audit_event

router = APIRouter(prefix="/v1", tags=["workspaces & auth"])


def _lock_workspace_row(db: Session, tenant_id: UUID) -> Workspace:
    """Serialize all membership/ownership mutations for a workspace via a row lock."""
    ws = db.execute(
        select(Workspace).where(Workspace.id == tenant_id).with_for_update()
    ).scalar_one_or_none()
    if ws is None:
        raise NotFoundError("WORKSPACE_NOT_FOUND", "Workspace not found")
    return ws


def _count_owners_locked(db: Session, tenant_id: UUID) -> int:
    return len(
        db.execute(
            select(Membership.id).where(
                Membership.tenant_id == tenant_id,
                Membership.role == Role.OWNER.value,
            )
        ).scalars().all()
    )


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
    # Serialize ALL membership changes under the workspace row lock to prevent ownership races!
    _lock_workspace_row(db, ctx.tenant_id)
    existing = db.execute(
        select(Membership)
        .where(
            Membership.tenant_id == ctx.tenant_id,
            Membership.user_id == body.user_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if existing is not None:
        if existing.role == Role.OWNER.value:
            if ctx.role != Role.OWNER:
                raise ConflictError("CANNOT_MODIFY_OWNER", "Only a workspace owner may modify an owner membership")
            if body.role != Role.OWNER.value and _count_owners_locked(db, ctx.tenant_id) <= 1:
                raise ConflictError(
                    "CANNOT_DOWNGRADE_LAST_OWNER",
                    "Workspace must retain at least one owner; use transfer-owner instead",
                )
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


@router.post("/workspaces/{workspace_id}/transfer-owner")
def transfer_ownership(
    workspace_id: UUID,
    body: OwnerTransferRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Explicit owner transfer requiring current owner role, fresh reauthentication, and slug confirmation."""
    if workspace_id != ctx.tenant_id:
        raise ConflictError("WORKSPACE_ID_MISMATCH", "Path workspace_id does not match X-Workspace-Id")
    if ctx.role != Role.OWNER:
        raise AuthorizationError("OWNER_REQUIRED", "Only a workspace owner can transfer ownership")
    if ctx.principal.auth_time is None:
        raise AuthenticationError(
            "REAUTH_REQUIRED",
            "Verified recent user authentication timestamp (auth_time) is required for owner transfer",
        )
    age_seconds = (datetime.now(UTC) - ctx.principal.auth_time).total_seconds()
    if age_seconds < -5 or age_seconds > settings.reauth_max_age_seconds:
        raise AuthenticationError("REAUTH_REQUIRED", "Please reauthenticate before transferring workspace ownership")
    if body.new_owner_user_id == ctx.principal.user_id:
        raise ConflictError("INVALID_OWNER_TRANSFER", "New owner must be a different workspace member")

    ws = _lock_workspace_row(db, ctx.tenant_id)
    if body.confirm_slug != ws.slug:
        raise ValidationError("CONFIRM_SLUG_MISMATCH", "Confirmation slug does not match this workspace")

    current_owner = db.execute(
        select(Membership)
        .where(Membership.tenant_id == ctx.tenant_id, Membership.user_id == ctx.principal.user_id)
        .with_for_update()
    ).scalar_one_or_none()
    target = db.execute(
        select(Membership)
        .where(Membership.tenant_id == ctx.tenant_id, Membership.user_id == body.new_owner_user_id)
        .with_for_update()
    ).scalar_one_or_none()
    if current_owner is None or current_owner.role != Role.OWNER.value:
        raise AuthorizationError("OWNER_REQUIRED", "Caller is no longer an active owner")
    if target is None:
        raise NotFoundError("MEMBERSHIP_NOT_FOUND", "Target user must already be a member of this workspace")

    target.role = Role.OWNER.value
    current_owner.role = body.keep_previous_owner_role
    db.flush()
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="workspace.owner_transferred",
        resource_type="workspace",
        resource_id=str(ctx.tenant_id),
        correlation_id=ctx.correlation_id,
        metadata={
            "previous_owner_role": body.keep_previous_owner_role,
            "new_owner_membership_id": str(target.id),
        },
    )
    payload: dict[str, object] = {
        "workspace_id": str(ctx.tenant_id),
        "previous_owner_user_id": ctx.principal.user_id,
        "previous_owner_role": current_owner.role,
        "new_owner_user_id": target.user_id,
        "new_owner_role": target.role,
    }
    db.commit()
    return payload


@router.get("/workspaces/{workspace_id}/memberships")
def list_memberships(
    workspace_id: UUID,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    if workspace_id != ctx.tenant_id:
        raise ConflictError("WORKSPACE_ID_MISMATCH", "Path workspace_id does not match X-Workspace-Id")
    require_permission(ctx.role, Permission.MEMBERSHIP_MANAGE)
    rows = db.execute(
        select(Membership)
        .where(Membership.tenant_id == ctx.tenant_id)
        .order_by(Membership.created_at.asc(), Membership.id.asc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()
    return {
        "memberships": [
            {
                "id": str(m.id),
                "tenant_id": str(m.tenant_id),
                "user_id": m.user_id,
                "email": m.email,
                "role": m.role,
                "created_at": m.created_at.isoformat(),
            }
            for m in rows
        ]
    }


@router.delete("/workspaces/{workspace_id}/memberships/{user_id}")
def revoke_membership(
    workspace_id: UUID,
    user_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if workspace_id != ctx.tenant_id:
        raise ConflictError("WORKSPACE_ID_MISMATCH", "Path workspace_id does not match X-Workspace-Id")
    require_permission(ctx.role, Permission.MEMBERSHIP_MANAGE)
    # Serialize concurrent owner deletions under the workspace row lock!
    _lock_workspace_row(db, ctx.tenant_id)
    target = db.execute(
        select(Membership)
        .where(Membership.tenant_id == ctx.tenant_id, Membership.user_id == user_id)
        .with_for_update()
    ).scalar_one_or_none()
    if target is None:
        raise NotFoundError("MEMBERSHIP_NOT_FOUND", "Membership not found")
    if target.role == Role.OWNER.value:
        if ctx.role != Role.OWNER:
            raise ConflictError("CANNOT_MODIFY_OWNER", "Only a workspace owner may revoke an owner membership")
        if _count_owners_locked(db, ctx.tenant_id) <= 1:
            raise ConflictError("CANNOT_REVOKE_LAST_OWNER", "Workspace must retain at least one owner")
    member_id = str(target.id)
    revoked_role = target.role
    db.delete(target)
    db.flush()
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="membership.revoked",
        resource_type="membership",
        resource_id=member_id,
        correlation_id=ctx.correlation_id,
        metadata={"role": revoked_role},
    )
    db.commit()
    return {"deleted": True, "user_id": user_id, "role": revoked_role}


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(
    workspace_id: UUID,
    confirm_slug: str = Query(min_length=1, max_length=128),
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Delete a workspace and cascade tenant-scoped DB rows (owner + fresh reauth + slug confirmation required)."""
    if workspace_id != ctx.tenant_id:
        raise ConflictError("WORKSPACE_ID_MISMATCH", "Path workspace_id does not match X-Workspace-Id")
    if ctx.role != Role.OWNER:
        raise AuthorizationError("OWNER_REQUIRED", "Only a workspace owner can delete a workspace")
    if ctx.principal.auth_time is None:
        raise AuthenticationError(
            "REAUTH_REQUIRED",
            "Verified recent user authentication timestamp (auth_time) is required for workspace deletion",
        )
    age_seconds = (datetime.now(UTC) - ctx.principal.auth_time).total_seconds()
    if age_seconds < -5 or age_seconds > settings.reauth_max_age_seconds:
        raise AuthenticationError("REAUTH_REQUIRED", "Please reauthenticate before deleting this workspace")

    ws = _lock_workspace_row(db, ctx.tenant_id)
    if confirm_slug != ws.slug:
        raise ValidationError("CONFIRM_SLUG_MISMATCH", "Confirmation slug does not match this workspace")

    deleted_slug = ws.slug
    # Delete child rows with ON DELETE RESTRICT foreign keys in safe order before cascading workspace.
    from axiara.db.models import Artifact, Evidence, Run, Snapshot

    db.query(Evidence).filter(Evidence.tenant_id == ctx.tenant_id).delete(synchronize_session=False)
    db.query(Snapshot).filter(Snapshot.tenant_id == ctx.tenant_id).delete(synchronize_session=False)
    db.query(Run).filter(Run.tenant_id == ctx.tenant_id).delete(synchronize_session=False)
    db.query(Artifact).filter(Artifact.tenant_id == ctx.tenant_id).delete(synchronize_session=False)
    db.delete(ws)
    db.commit()
    return {"deleted": True, "workspace_id": str(workspace_id), "slug": deleted_slug}
