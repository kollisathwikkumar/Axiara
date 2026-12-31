"""Additive production hardening migration: scheduler discovery, worker heartbeats, shared egress quota, workspace settings, origin_authority.

Revision ID: 0006_production_hardening
Revises: 0005_bridge_and_keys

NOTE ON ROLLBACK:
This migration is strictly additive and backward-compatible with prior application code.
In production, prefer rolling back application containers while keeping this compatible schema;
do NOT run destructive downgrades against live evidence or nonce state.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0006_production_hardening"
down_revision = "0005_bridge_and_keys"
branch_labels = None
depends_on = None

_TENANT_INITPLAN = "(SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)"


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())

    # 1. Distinguish native Python runs from reconciled legacy D1 history (additive).
    op.execute(
        sa.text(
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS origin_authority VARCHAR(32) NOT NULL DEFAULT 'python'"
        )
    )

    # 2. Per-workspace settings (model preference) protected by FORCE RLS.
    if "workspace_settings" not in existing:
        op.create_table(
            "workspace_settings",
            sa.Column(
                "tenant_id",
                PGUUID(as_uuid=True),
                sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("llm_model", sa.String(64), nullable=True),
            sa.Column("updated_by", sa.String(256), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    op.execute(sa.text("ALTER TABLE workspace_settings ENABLE ROW LEVEL SECURITY"))
    op.execute(sa.text("ALTER TABLE workspace_settings FORCE ROW LEVEL SECURITY"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspace_settings_tenant_isolation ON workspace_settings"))
    op.execute(
        sa.text(
            f"""
            CREATE POLICY workspace_settings_tenant_isolation ON workspace_settings
            FOR ALL
            USING (tenant_id = {_TENANT_INITPLAN})
            WITH CHECK (tenant_id = {_TENANT_INITPLAN})
            """
        )
    )

    # 3. Non-tenant operational heartbeat table for readiness monitoring.
    if "worker_heartbeats" not in existing:
        op.create_table(
            "worker_heartbeats",
            sa.Column("worker_id", sa.String(128), primary_key=True),
            sa.Column("role", sa.String(32), nullable=False, server_default="worker"),
            sa.Column("hostname", sa.String(128), nullable=False, server_default=""),
            sa.Column("version", sa.String(64), nullable=False, server_default=""),
            sa.Column("active_tasks", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    # 4. Shared atomic egress quota table (stores hashed bucket keys only — zero payloads).
    if "egress_quota_events" not in existing:
        op.create_table(
            "egress_quota_events",
            sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
            sa.Column("bucket_key_hash", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index(
            "ix_egress_quota_bucket_created",
            "egress_quota_events",
            ["bucket_key_hash", "created_at"],
        )

    # 5. Internal non-tenant queue index table + SECURITY DEFINER trigger & read functions.
    #    This allows dynamic tenant discovery and aggregate queue health under strict FORCE RLS
    #    on `tasks` and `runs` WITHOUT granting BYPASSRLS or weakening tenant isolation policies,
    #    and works on managed PostgreSQL where migrator lacks CREATEROLE/BYPASSRLS.
    if "task_queue_index" not in existing:
        op.create_table(
            "task_queue_index",
            sa.Column("task_id", PGUUID(as_uuid=True), primary_key=True),
            sa.Column("tenant_id", PGUUID(as_uuid=True), nullable=False),
            sa.Column("run_id", PGUUID(as_uuid=True), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("attempt_no", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_task_queue_index_active",
            "task_queue_index",
            ["status", "lease_until", "created_at"],
        )
        op.create_index("ix_task_queue_index_run", "task_queue_index", ["tenant_id", "run_id"])

    op.execute(sa.text("REVOKE ALL ON TABLE task_queue_index FROM PUBLIC"))
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION axiara_sync_task_queue_index()
            RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            BEGIN
              IF TG_OP = 'DELETE' THEN
                DELETE FROM public.task_queue_index WHERE task_id = OLD.id;
                RETURN OLD;
              END IF;
              IF NEW.status IN ('COMPLETED', 'FAILED', 'CANCELLED') THEN
                DELETE FROM public.task_queue_index WHERE task_id = NEW.id;
              ELSE
                INSERT INTO public.task_queue_index
                  (task_id, tenant_id, run_id, status, attempt_no, max_attempts, cancel_requested, lease_until, created_at)
                VALUES
                  (NEW.id, NEW.tenant_id, NEW.run_id, NEW.status, NEW.attempt_no, NEW.max_attempts,
                   COALESCE((SELECT r.cancel_requested FROM public.runs r WHERE r.tenant_id = NEW.tenant_id AND r.id = NEW.run_id), false),
                   NEW.lease_until, NEW.created_at)
                ON CONFLICT (task_id) DO UPDATE SET
                  status = EXCLUDED.status,
                  attempt_no = EXCLUDED.attempt_no,
                  max_attempts = EXCLUDED.max_attempts,
                  cancel_requested = EXCLUDED.cancel_requested,
                  lease_until = EXCLUDED.lease_until;
              END IF;
              RETURN NEW;
            END;
            $$;
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION axiara_sync_run_cancel_index()
            RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            BEGIN
              IF NEW.cancel_requested IS TRUE THEN
                DELETE FROM public.task_queue_index WHERE tenant_id = NEW.tenant_id AND run_id = NEW.id;
              END IF;
              RETURN NEW;
            END;
            $$;
            """
        )
    )
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_tasks_sync_queue_index ON tasks"))
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_tasks_sync_queue_index
            AFTER INSERT OR UPDATE OR DELETE ON tasks
            FOR EACH ROW EXECUTE FUNCTION axiara_sync_task_queue_index();
            """
        )
    )
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_runs_sync_cancel_index ON runs"))
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_runs_sync_cancel_index
            AFTER UPDATE OF cancel_requested ON runs
            FOR EACH ROW EXECUTE FUNCTION axiara_sync_run_cancel_index();
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION axiara_active_work_tenants(p_limit integer DEFAULT 100)
            RETURNS TABLE(tenant_id uuid)
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
              SELECT sub.tenant_id
              FROM (
                SELECT q.tenant_id, MIN(q.created_at) AS oldest_task_at
                FROM public.task_queue_index q
                WHERE q.cancel_requested = false
                  AND q.attempt_no < q.max_attempts
                  AND (
                    q.status = 'PENDING'
                    OR (q.status = 'LEASED' AND q.lease_until < now())
                  )
                GROUP BY q.tenant_id
                ORDER BY oldest_task_at ASC
                LIMIT LEAST(GREATEST(COALESCE(p_limit, 100), 1), 500)
              ) sub;
            $$;
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION axiara_queue_health()
            RETURNS TABLE(pending_count bigint, leased_count bigint, oldest_pending_age_seconds double precision)
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
              SELECT
                COUNT(*) FILTER (WHERE q.status = 'PENDING')::bigint AS pending_count,
                COUNT(*) FILTER (WHERE q.status = 'LEASED')::bigint AS leased_count,
                COALESCE(
                  EXTRACT(EPOCH FROM (now() - MIN(q.created_at) FILTER (WHERE q.status = 'PENDING'))),
                  0.0
                )::double precision AS oldest_pending_age_seconds
              FROM public.task_queue_index q
              WHERE q.cancel_requested = false;
            $$;
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION axiara_worker_health(p_max_age_seconds integer DEFAULT 90)
            RETURNS TABLE(active_workers bigint, freshest_heartbeat_age_seconds double precision)
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
              SELECT
                COUNT(*) FILTER (
                  WHERE last_heartbeat_at >= now() - make_interval(secs => LEAST(GREATEST(COALESCE(p_max_age_seconds, 90), 5), 3600))
                )::bigint AS active_workers,
                COALESCE(
                  EXTRACT(EPOCH FROM (now() - MAX(last_heartbeat_at))),
                  -1.0
                )::double precision AS freshest_heartbeat_age_seconds
              FROM public.worker_heartbeats;
            $$;
            """
        )
    )
    op.execute(sa.text("REVOKE ALL ON FUNCTION axiara_active_work_tenants(integer) FROM PUBLIC"))
    op.execute(sa.text("REVOKE ALL ON FUNCTION axiara_queue_health() FROM PUBLIC"))
    op.execute(sa.text("REVOKE ALL ON FUNCTION axiara_worker_health(integer) FROM PUBLIC"))
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'axiara_app') THEN
                REVOKE ALL ON TABLE public.task_queue_index FROM axiara_app;
                GRANT EXECUTE ON FUNCTION axiara_active_work_tenants(integer) TO axiara_app;
                GRANT EXECUTE ON FUNCTION axiara_queue_health() TO axiara_app;
                GRANT EXECUTE ON FUNCTION axiara_worker_health(integer) TO axiara_app;
              END IF;
            END;
            $$;
            """
        )
    )


def downgrade() -> None:
    # Intentionally conservative: drop only newly added functions/operational tables,
    # never touching pre-existing evidence or nonce records. Prefer app rollback over schema downgrade.
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_runs_sync_cancel_index ON runs"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_tasks_sync_queue_index ON tasks"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS axiara_sync_run_cancel_index()"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS axiara_sync_task_queue_index()"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS axiara_worker_health(integer)"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS axiara_queue_health()"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS axiara_active_work_tenants(integer)"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_task_queue_index_run"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_task_queue_index_active"))
    op.execute(sa.text("DROP TABLE IF EXISTS task_queue_index"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_egress_quota_bucket_created"))
    op.execute(sa.text("DROP TABLE IF EXISTS egress_quota_events"))
    op.execute(sa.text("DROP TABLE IF EXISTS worker_heartbeats"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspace_settings_tenant_isolation ON workspace_settings"))
    op.execute(sa.text("ALTER TABLE workspace_settings NO FORCE ROW LEVEL SECURITY"))
    op.execute(sa.text("ALTER TABLE workspace_settings DISABLE ROW LEVEL SECURITY"))
    op.execute(sa.text("DROP TABLE IF EXISTS workspace_settings"))
    op.execute(sa.text("ALTER TABLE runs DROP COLUMN IF EXISTS origin_authority"))
