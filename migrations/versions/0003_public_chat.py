"""Add explicit opt-in for public conversational egress.

Revision ID: 0003_public_chat
Revises: 0002_hardening
"""
from alembic import op

revision = "0003_public_chat"
down_revision = "0002_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The initial migration creates current metadata on fresh installations.
    op.execute("ALTER TABLE privacy_policies ADD COLUMN IF NOT EXISTS allow_public_chat boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.drop_column("privacy_policies", "allow_public_chat")
