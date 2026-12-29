"""Initial Axiara schema with tenant-scoped composite FKs and FORCE ROW LEVEL SECURITY.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from axiara.db.models import TENANT_SCOPED_TABLES, Base

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_EXPR = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_ACTOR_EXPR = "NULLIF(current_setting('app.actor_id', true), '')"


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    # Enable and FORCE RLS on workspaces (self-scoped by tenant_id or member actor_id)
    op.execute(sa.text("ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY"))
    op.execute(sa.text("ALTER TABLE workspaces FORCE ROW LEVEL SECURITY"))
    op.execute(
        sa.text(
            f"""
            CREATE POLICY workspaces_select_policy ON workspaces
            FOR SELECT
            USING (
                id = {_TENANT_EXPR}
                OR created_by = {_ACTOR_EXPR}
                OR EXISTS (
                    SELECT 1 FROM memberships m
                    WHERE m.tenant_id = workspaces.id
                      AND m.user_id = {_ACTOR_EXPR}
                )
            )
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            CREATE POLICY workspaces_insert_policy ON workspaces
            FOR INSERT
            WITH CHECK (created_by = {_ACTOR_EXPR})
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            CREATE POLICY workspaces_modify_policy ON workspaces
            FOR UPDATE
            USING (id = {_TENANT_EXPR})
            WITH CHECK (id = {_TENANT_EXPR})
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            CREATE POLICY workspaces_delete_policy ON workspaces
            FOR DELETE
            USING (id = {_TENANT_EXPR})
            """
        )
    )

    # Special RLS policy on memberships: users may read their own memberships via actor_id
    # AND all members of their active tenant via tenant_id; writes strictly require tenant_id.
    op.execute(sa.text("ALTER TABLE memberships ENABLE ROW LEVEL SECURITY"))
    op.execute(sa.text("ALTER TABLE memberships FORCE ROW LEVEL SECURITY"))
    op.execute(
        sa.text(
            f"""
            CREATE POLICY memberships_select_policy ON memberships
            FOR SELECT
            USING (
                tenant_id = {_TENANT_EXPR}
                OR user_id = {_ACTOR_EXPR}
            )
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            CREATE POLICY memberships_write_policy ON memberships
            FOR ALL
            USING (tenant_id = {_TENANT_EXPR})
            WITH CHECK (tenant_id = {_TENANT_EXPR})
            """
        )
    )

    # Strict tenant isolation on every other tenant-scoped table
    for table_name in TENANT_SCOPED_TABLES:
        if table_name == "memberships":
            continue
        op.execute(sa.text(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY"))
        op.execute(
            sa.text(
                f"""
                CREATE POLICY {table_name}_tenant_isolation ON {table_name}
                FOR ALL
                USING (tenant_id = {_TENANT_EXPR})
                WITH CHECK (tenant_id = {_TENANT_EXPR})
                """
            )
        )


def downgrade() -> None:
    for table_name in TENANT_SCOPED_TABLES:
        if table_name == "memberships":
            op.execute(sa.text("DROP POLICY IF EXISTS memberships_write_policy ON memberships"))
            op.execute(sa.text("DROP POLICY IF EXISTS memberships_select_policy ON memberships"))
        else:
            op.execute(sa.text(f"DROP POLICY IF EXISTS {table_name}_tenant_isolation ON {table_name}"))
        op.execute(sa.text(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY"))

    op.execute(sa.text("DROP POLICY IF EXISTS workspaces_delete_policy ON workspaces"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspaces_modify_policy ON workspaces"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspaces_insert_policy ON workspaces"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspaces_select_policy ON workspaces"))
    op.execute(sa.text("ALTER TABLE workspaces NO FORCE ROW LEVEL SECURITY"))
    op.execute(sa.text("ALTER TABLE workspaces DISABLE ROW LEVEL SECURITY"))

    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
