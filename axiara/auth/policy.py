"""Role-based access control permission matrix."""

from __future__ import annotations

from enum import StrEnum

from axiara.core.errors import AuthorizationError
from axiara.core.types import Role


class Permission(StrEnum):
    WORKSPACE_MANAGE = "workspace:manage"
    MEMBERSHIP_MANAGE = "membership:manage"
    PRIVACY_POLICY_MANAGE = "privacy_policy:manage"
    PRIVACY_POLICY_READ = "privacy_policy:read"
    SOURCE_REGISTER = "source:register"
    SOURCE_INGEST = "source:ingest"
    SOURCE_READ = "source:read"
    SNAPSHOT_APPROVE = "snapshot:approve"
    CONTRACT_CREATE = "contract:create"
    CONTRACT_APPROVE = "contract:approve"
    CONTRACT_READ = "contract:read"
    RUN_CREATE = "run:create"
    RUN_CANCEL = "run:cancel"
    RUN_READ = "run:read"
    EVIDENCE_READ = "evidence:read"
    EXPORT_CREATE = "export:create"
    AUDIT_READ = "audit:read"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.ADMIN: frozenset(Permission) - {Permission.WORKSPACE_MANAGE},
    Role.REVIEWER: frozenset(
        {
            Permission.PRIVACY_POLICY_READ,
            Permission.SOURCE_READ,
            Permission.SNAPSHOT_APPROVE,
            Permission.CONTRACT_CREATE,
            Permission.CONTRACT_APPROVE,
            Permission.CONTRACT_READ,
            Permission.RUN_CREATE,
            Permission.RUN_CANCEL,
            Permission.RUN_READ,
            Permission.EVIDENCE_READ,
            Permission.EXPORT_CREATE,
            Permission.AUDIT_READ,
        }
    ),
    Role.ANALYST: frozenset(
        {
            Permission.PRIVACY_POLICY_READ,
            Permission.SOURCE_REGISTER,
            Permission.SOURCE_INGEST,
            Permission.SOURCE_READ,
            Permission.CONTRACT_CREATE,
            Permission.CONTRACT_READ,
            Permission.RUN_CREATE,
            Permission.RUN_CANCEL,
            Permission.RUN_READ,
            Permission.EVIDENCE_READ,
            Permission.EXPORT_CREATE,
        }
    ),
    Role.VIEWER: frozenset(
        {
            Permission.SOURCE_READ,
            Permission.CONTRACT_READ,
            Permission.RUN_READ,
            Permission.EVIDENCE_READ,
        }
    ),
}


def has_permission(role: str | Role, permission: Permission) -> bool:
    try:
        parsed_role = Role(role)
    except ValueError:
        return False
    return permission in ROLE_PERMISSIONS[parsed_role]


def require_permission(role: str | Role, permission: Permission) -> None:
    if not has_permission(role, permission):
        raise AuthorizationError(
            reason_code="INSUFFICIENT_ROLE",
            message=f"Role '{role}' lacks permission '{permission.value}'",
        )
