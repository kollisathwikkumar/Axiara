"""Hardening migration: composite FKs, partial indexes, updated_at triggers, and InitPlan RLS.

Revision ID: 0002_hardening
Revises: 0001_initial_schema
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from axiara.db.models import TENANT_SCOPED_TABLES

revision: str = "0002_hardening"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_INITPLAN = "(SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)"
_ACTOR_INITPLAN = "(SELECT NULLIF(current_setting('app.actor_id', true), ''))"


def upgrade() -> None:
    # 1. Bind checks and evidence to (tenant_id, run_id, claim_id) so cross-run attachment is impossible
    op.execute(sa.text("ALTER TABLE claims ADD CONSTRAINT uq_claims_tenant_run_id UNIQUE (tenant_id, run_id, id)"))
    op.execute(
        sa.text(
            """
            ALTER TABLE checks
              DROP CONSTRAINT IF EXISTS checks_tenant_id_claim_id_fkey,
              ADD CONSTRAINT fk_checks_tenant_run_claim
                FOREIGN KEY (tenant_id, run_id, claim_id)
                REFERENCES claims (tenant_id, run_id, id) ON DELETE CASCADE
            """
        )
    )
    op.execute(
        sa.text(
            """
            ALTER TABLE evidence
              DROP CONSTRAINT IF EXISTS evidence_tenant_id_claim_id_fkey,
              ADD CONSTRAINT fk_evidence_tenant_run_claim
                FOREIGN KEY (tenant_id, run_id, claim_id)
                REFERENCES claims (tenant_id, run_id, id) ON DELETE CASCADE,
              ADD CONSTRAINT fk_evidence_tenant_artifact
                FOREIGN KEY (tenant_id, artifact_id)
                REFERENCES artifacts (tenant_id, id) ON DELETE RESTRICT
            """
        )
    )

    # 2. Additional composite tenant-scoped FKs
    op.execute(
        sa.text(
            """
            ALTER TABLE privacy_decisions
              ADD CONSTRAINT fk_privacy_decisions_tenant_run
                FOREIGN KEY (tenant_id, run_id)
                REFERENCES runs (tenant_id, id) ON DELETE SET NULL (run_id)
            """
        )
    )
    op.execute(
        sa.text(
            """
            ALTER TABLE snapshots
              ADD CONSTRAINT fk_snapshots_tenant_raw_artifact
                FOREIGN KEY (tenant_id, raw_artifact_id)
                REFERENCES artifacts (tenant_id, id) ON DELETE RESTRICT,
              ADD CONSTRAINT fk_snapshots_tenant_quality_artifact
                FOREIGN KEY (tenant_id, quality_ref)
                REFERENCES artifacts (tenant_id, id) ON DELETE RESTRICT
            """
        )
    )
    op.execute(
        sa.text(
            """
            ALTER TABLE contracts
              ADD CONSTRAINT fk_contracts_tenant_parent
                FOREIGN KEY (tenant_id, parent_id)
                REFERENCES contracts (tenant_id, id) ON DELETE RESTRICT
            """
        )
    )
    op.execute(
        sa.text(
            """
            ALTER TABLE runs
              ADD CONSTRAINT fk_runs_tenant_parent
                FOREIGN KEY (tenant_id, parent_run_id)
                REFERENCES runs (tenant_id, id) ON DELETE SET NULL (parent_run_id)
            """
        )
    )
    op.execute(
        sa.text(
            """
            ALTER TABLE outbox
              ADD CONSTRAINT fk_outbox_tenant_run
                FOREIGN KEY (tenant_id, run_id)
                REFERENCES runs (tenant_id, id) ON DELETE CASCADE
            """
        )
    )

    # 3. DB-level updated_at trigger (fires even on SQLAlchemy Core UPDATE statements!)
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION axiara_set_updated_at()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
              NEW.updated_at := now();
              RETURN NEW;
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_runs_updated_at BEFORE UPDATE ON runs
              FOR EACH ROW EXECUTE FUNCTION axiara_set_updated_at()
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_tasks_updated_at BEFORE UPDATE ON tasks
              FOR EACH ROW EXECUTE FUNCTION axiara_set_updated_at()
            """
        )
    )

    # 4. Partial & hot-path indexes
    op.execute(sa.text("DROP INDEX IF EXISTS ix_outbox_unpublished"))
    op.execute(
        sa.text(
            "CREATE INDEX ix_outbox_unpublished ON outbox (tenant_id, created_at, id) WHERE published_at IS NULL"
        )
    )
    op.execute(sa.text("DROP INDEX IF EXISTS ix_tasks_status_lease"))
    op.execute(
        sa.text(
            "CREATE INDEX ix_tasks_pending_claim ON tasks (tenant_id, created_at, id) WHERE status = 'PENDING'"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX ix_tasks_leased_expiry ON tasks (tenant_id, lease_until, created_at, id) WHERE status = 'LEASED'"
        )
    )
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_runs_tenant_created ON runs (tenant_id, created_at DESC)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_claims_tenant_run ON claims (tenant_id, run_id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_evidence_tenant_claim ON evidence (tenant_id, claim_id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_checks_tenant_claim ON checks (tenant_id, claim_id)"))
    op.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS uq_attempts_task_fencing ON attempts (tenant_id, task_id, fencing_token)"))

    # 5. Upgrade RLS policies to InitPlan `(SELECT NULLIF(...))` & separate memberships write policies
    op.execute(sa.text("DROP POLICY IF EXISTS memberships_write_policy ON memberships"))
    op.execute(sa.text("DROP POLICY IF EXISTS memberships_select_policy ON memberships"))
    op.execute(
        sa.text(
            f"""
            CREATE POLICY memberships_select_policy ON memberships
            FOR SELECT
            USING (tenant_id = {_TENANT_INITPLAN} OR user_id = {_ACTOR_INITPLAN})
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            CREATE POLICY memberships_insert_policy ON memberships
            FOR INSERT
            WITH CHECK (tenant_id = {_TENANT_INITPLAN})
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            CREATE POLICY memberships_update_policy ON memberships
            FOR UPDATE
            USING (tenant_id = {_TENANT_INITPLAN})
            WITH CHECK (tenant_id = {_TENANT_INITPLAN})
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            CREATE POLICY memberships_delete_policy ON memberships
            FOR DELETE
            USING (tenant_id = {_TENANT_INITPLAN})
            """
        )
    )

    for table_name in TENANT_SCOPED_TABLES:
        if table_name == "memberships":
            continue
        op.execute(sa.text(f"DROP POLICY IF EXISTS {table_name}_tenant_isolation ON {table_name}"))
        op.execute(
            sa.text(
                f"""
                CREATE POLICY {table_name}_tenant_isolation ON {table_name}
                FOR ALL
                USING (tenant_id = {_TENANT_INITPLAN})
                WITH CHECK (tenant_id = {_TENANT_INITPLAN})
                """
            )
        )


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_tasks_updated_at ON tasks"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_runs_updated_at ON runs"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS axiara_set_updated_at()"))
    op.execute(sa.text("DROP INDEX IF EXISTS uq_attempts_task_fencing"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_checks_tenant_claim"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_evidence_tenant_claim"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_claims_tenant_run"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_runs_tenant_created"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_tasks_leased_expiry"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_tasks_pending_claim"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_outbox_unpublished"))
    op.execute(sa.text("ALTER TABLE outbox DROP CONSTRAINT IF EXISTS fk_outbox_tenant_run"))
    op.execute(sa.text("ALTER TABLE runs DROP CONSTRAINT IF EXISTS fk_runs_tenant_parent"))
    op.execute(sa.text("ALTER TABLE contracts DROP CONSTRAINT IF EXISTS fk_contracts_tenant_parent"))
    op.execute(sa.text("ALTER TABLE snapshots DROP CONSTRAINT IF EXISTS fk_snapshots_tenant_quality_artifact"))
    op.execute(sa.text("ALTER TABLE snapshots DROP CONSTRAINT IF EXISTS fk_snapshots_tenant_raw_artifact"))
    op.execute(sa.text("ALTER TABLE privacy_decisions DROP CONSTRAINT IF EXISTS fk_privacy_decisions_tenant_run"))
    op.execute(sa.text("ALTER TABLE evidence DROP CONSTRAINT IF EXISTS fk_evidence_tenant_artifact"))
    op.execute(sa.text("ALTER TABLE evidence DROP CONSTRAINT IF EXISTS fk_evidence_tenant_run_claim"))
    op.execute(sa.text("ALTER TABLE checks DROP CONSTRAINT IF EXISTS fk_checks_tenant_run_claim"))
    op.execute(sa.text("ALTER TABLE claims DROP CONSTRAINT IF EXISTS uq_claims_tenant_run_id"))
