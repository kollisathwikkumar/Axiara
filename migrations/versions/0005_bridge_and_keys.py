"""Add bridge nonce replay table, run plan/change_summary columns, and evidence signing_key_id.

Revision ID: 0005_bridge_and_keys
Revises: 0004_conversations
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_bridge_and_keys"
down_revision = "0004_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())

    if "bridge_nonces" not in existing:
        op.create_table(
            "bridge_nonces",
            sa.Column("jti", sa.String(128), primary_key=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_bridge_nonces_expires_at", "bridge_nonces", ["expires_at"])

    op.execute(sa.text("ALTER TABLE runs ADD COLUMN IF NOT EXISTS plan_json JSONB"))
    op.execute(sa.text("ALTER TABLE runs ADD COLUMN IF NOT EXISTS change_summary TEXT"))
    op.execute(sa.text("ALTER TABLE evidence ADD COLUMN IF NOT EXISTS signing_key_id VARCHAR(64)"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE evidence DROP COLUMN IF EXISTS signing_key_id"))
    op.execute(sa.text("ALTER TABLE runs DROP COLUMN IF EXISTS change_summary"))
    op.execute(sa.text("ALTER TABLE runs DROP COLUMN IF EXISTS plan_json"))
    op.drop_index("ix_bridge_nonces_expires_at", table_name="bridge_nonces")
    op.drop_table("bridge_nonces")
