"""Add persistent per-user, per-workspace conversation history tables with FORCE RLS.

Revision ID: 0004_conversations
Revises: 0003_public_chat
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0004_conversations"
down_revision = "0003_public_chat"
branch_labels = None
depends_on = None

_TENANT_EXPR = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())

    if "conversations" not in existing:
        op.create_table(
            "conversations",
            sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
            sa.Column("tenant_id", PGUUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(256), nullable=False),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("tenant_id", "id", name="uq_conversations_tenant_id"),
        )
        op.create_index(
            "ix_conversations_tenant_user_updated",
            "conversations",
            ["tenant_id", "user_id", "updated_at"],
        )

    if "conversation_messages" not in existing:
        op.create_table(
            "conversation_messages",
            sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
            sa.Column("tenant_id", PGUUID(as_uuid=True), nullable=False),
            sa.Column("conversation_id", PGUUID(as_uuid=True), nullable=False),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("prompt", sa.Text(), nullable=False),
            sa.Column("attachment_name", sa.String(128), nullable=True),
            sa.Column("run_id", PGUUID(as_uuid=True), nullable=True),
            sa.Column("response_json", JSONB(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("conversation_id", "seq", name="uq_conversation_messages_seq"),
            sa.ForeignKeyConstraint(
                ["tenant_id", "conversation_id"],
                ["conversations.tenant_id", "conversations.id"],
                ondelete="CASCADE",
            ),
        )
        op.create_index(
            "ix_conversation_messages_tenant_conv_seq",
            "conversation_messages",
            ["tenant_id", "conversation_id", "seq"],
        )

    for tbl in ("conversations", "conversation_messages"):
        op.execute(sa.text(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}"))
        op.execute(
            sa.text(
                f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                FOR ALL
                USING (tenant_id = {_TENANT_EXPR})
                WITH CHECK (tenant_id = {_TENANT_EXPR})
                """
            )
        )


def downgrade() -> None:
    for tbl in ("conversation_messages", "conversations"):
        op.execute(sa.text(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}"))
        op.execute(sa.text(f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY"))
    op.drop_index("ix_conversation_messages_tenant_conv_seq", table_name="conversation_messages")
    op.drop_table("conversation_messages")
    op.drop_index("ix_conversations_tenant_user_updated", table_name="conversations")
    op.drop_table("conversations")
