"""FastAPI authentication and tenant authorization dependencies.

Never trusts a tenant_id without verifying an authenticated user's Membership row
and binding `app.tenant_id` transaction-locally for PostgreSQL RLS.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.auth.oidc import verify_bearer_token
from axiara.auth.policy import Permission, require_permission
from axiara.auth.service_assertion import verify_service_assertion
from axiara.config import Settings, get_settings
from axiara.core.errors import AuthenticationError, AuthorizationError, ValidationError
from axiara.core.types import Principal, Role
from axiara.db.models import Membership
from axiara.db.rls import set_actor_only_context, set_tenant_context
from axiara.db.session import get_db


@dataclass(frozen=True)
class TenantContext:
    tenant_id: UUID
    principal: Principal
    role: Role
    correlation_id: str | None = None


async def get_current_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    x_axiara_assertion: str | None = Header(default=None, alias="X-Axiara-Assertion"),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Principal:
    if authorization and x_axiara_assertion:
        raise AuthenticationError("AMBIGUOUS_AUTH_HEADERS", "Provide either Authorization or X-Axiara-Assertion, not both")

    eff_mode = settings.effective_auth_mode
    if x_axiara_assertion:
        if eff_mode == "oidc":
            raise AuthenticationError("BRIDGE_AUTH_DISABLED", "Service assertion auth is disabled in auth_mode=oidc")
        body_bytes = await request.body() if request.method.upper() not in ("GET", "HEAD") else b""
        expected_path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        expected_ws = (request.headers.get("X-Workspace-Id") or "").strip().lower()
        body_sha = hashlib.sha256(body_bytes).hexdigest()
        # Commit nonce reservation immediately so a replayed request is blocked even if a later check fails!
        principal = verify_service_assertion(
            x_axiara_assertion.strip(),
            settings,
            db=db,
            expected_method=request.method.upper(),
            expected_path=expected_path,
            expected_workspace_id=expected_ws,
            expected_body_sha256=body_sha,
            allow_memory_replay=False,
        )
        db.commit()
        return principal

    if eff_mode == "bridge":
        raise AuthenticationError("BEARER_AUTH_DISABLED", "Bearer token authentication is disabled in auth_mode=bridge")
    if not authorization:
        raise AuthenticationError("AUTH_HEADER_MISSING", "Authorization header is required")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthenticationError("AUTH_SCHEME_INVALID", "Bearer authorization scheme required")
    return verify_bearer_token(parts[1].strip(), settings)


def parse_workspace_header(x_workspace_id: str | None) -> UUID:
    if not x_workspace_id:
        raise ValidationError("WORKSPACE_HEADER_MISSING", "X-Workspace-Id header is required")
    try:
        return UUID(x_workspace_id.strip())
    except ValueError as exc:
        raise ValidationError("WORKSPACE_HEADER_INVALID", "X-Workspace-Id must be a valid UUID") from exc


def resolve_tenant_context(
    *,
    db: Session,
    principal: Principal,
    tenant_id: UUID,
    required_permission: Permission | None = None,
    correlation_id: str | None = None,
) -> TenantContext:
    # Bind tenant context transaction-locally first so RLS lets us look up membership for this tenant+actor
    set_actor_only_context(db, principal.user_id)
    membership = db.execute(
        select(Membership).where(
            Membership.tenant_id == tenant_id,
            Membership.user_id == principal.user_id,
        )
    ).scalar_one_or_none()
    if membership is None:
        raise AuthorizationError("NOT_WORKSPACE_MEMBER", "Caller is not a member of this workspace")
    role = Role(membership.role)
    if required_permission is not None:
        require_permission(role, required_permission)
    set_tenant_context(db, tenant_id, principal.user_id)
    return TenantContext(
        tenant_id=tenant_id,
        principal=principal,
        role=role,
        correlation_id=correlation_id,
    )


def get_tenant_context(
    principal: Principal = Depends(get_current_principal),
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-Id"),
    x_correlation_id: str | None = Header(default=None, alias="X-Correlation-Id"),
    db: Session = Depends(get_db),
) -> TenantContext:
    tenant_id = parse_workspace_header(x_workspace_id)
    return resolve_tenant_context(
        db=db,
        principal=principal,
        tenant_id=tenant_id,
        correlation_id=x_correlation_id,
    )
