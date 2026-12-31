# Axiara Operations, Deployment & Production Parity Guide

This document describes the single-authority architecture, route parity matrix, environment variable names, additive migrations, staging cutover/rollback plan, backup/restore drill, and remaining blockers before production sign-off. **No secret values are stored here.**

## 1. Architecture & Trust Boundaries

```text
Browser (Next.js on Cloudflare Pages)
   │  HttpOnly Better Auth session cookie (same-origin /api/backend/*)
   ▼
Cloudflare Worker (`axiara-api`, AUTHORITY_MODE=python — Identity Bridge + Reverse Proxy)
   │  Validates Better Auth session cookie, strips browser Cookie/Authorization/unsigned headers,
   │  mints short-lived signed `X-Axiara-Assertion` (HKDF-SHA256 + HS256, kid, jti, <=120s,
   │  bound to HTTP method `m`, path+query `p`, workspace `w`, SHA-256 body digest `bh`,
   │  and genuine user authentication timestamp `auth_time` from Better Auth `session.createdAt`
   │  — never defaulted to assertion `iat` or `updatedAt`).
   │  NEVER consults D1 for workspaces, memberships, Ask, conversations, policy, or runs.
   │  Rejects incomplete/partial bridge config with HTTP 503 (`BACKEND_BRIDGE_INCOMPLETE`).
   ▼
Python FastAPI API (`auth_mode=bridge`, non-owner NOBYPASSRLS DB role)
   │  Verifies assertion signature + kid + iss + aud + exp + method/path/workspace/body binding
   │  Atomically records `jti` in PG `bridge_nonces` (retained until exp + 5s skew + 30s margin;
   │  bounded batch cleanup in worker; fails closed with 503 if unavailable).
   │  Resolves authoritative PG `memberships` (workspace-row-locked mutations, transfer-owner w/ reauth)
   │  and binds transaction-local `app.tenant_id` (FORCE ROW LEVEL SECURITY).
   ├──► PostgreSQL 17 (metadata, contracts, runs, tasks, task_queue_index, attempts, outbox,
   │                   run_events, lineage, bridge_nonces, worker_heartbeats, egress_quota_events,
   │                   workspace_settings)
   ├──► Private Backblaze B2 (content-addressed quarantine, snapshots, quality reports, evidence, exports)
   ├──► Leased Python Worker (`axiara.workflow.worker_main`, NOBYPASSRLS dynamic tenant discovery
   │    via `axiara_active_work_tenants()` reading non-tenant `task_queue_index` trigger table,
   │    heartbeats, bounded nonce purge, short TX + fencing tokens + commit-time dependency recheck)
   │       └──► Isolated Checker Runner (`axiara.verify.runner_service`, `checker-internal` network,
   │            no DB/B2/LLM secrets, read-only rootfs, cap_drop=ALL, pids/mem/cpu limits,
   │            process-tree kill on timeout/cancel)
   └──► Standalone Provider Egress Gateway (`axiara.reason.gateway_service`, minimal
        `GatewaySettings`, ONLY service holding `AXIARA_DEEPSEEK_API_KEY` and attached to
        `provider-egress`; shared atomic PG quota store failing closed on DB outage;
        mandatory Shield clearance token on every request + strict projection schemas;
        API/worker refuse direct provider fallback in staging/production)
           └──► DeepSeek API (public/approved projections only; no direct worker egress)
```

### Permission Matrix

| Capability | `owner` | `admin` | `reviewer` | `analyst` | `viewer` |
|---|---|---|---|---|---|
| Transfer ownership (fresh reauth + slug confirm) | Yes | No | No | No | No |
| Manage workspace settings & storage probe | Yes | Yes | No | No | No |
| Manage/revoke memberships* | Yes | Yes* | No | No | No |
| Manage privacy policy | Yes | Yes | No | No | No |
| Read privacy policy/decisions | Yes | Yes | Yes | Yes | No |
| Read audit events | Yes | Yes | Yes | No | No |
| Register/ingest sources | Yes | Yes | No | Yes | No |
| Approve/reject snapshots & contracts | Yes | Yes | Yes | No | No |
| Create contracts, runs, revisions, exports | Yes | Yes | Yes | Yes | No |
| Read sources, contracts, runs, evidence | Yes | Yes | Yes | Yes | Yes |

\* All membership mutations serialize under `SELECT ... FROM workspaces WHERE id = :tid FOR UPDATE`. Admins cannot modify or revoke `owner` memberships; neither upsert nor delete may remove or downgrade the last `owner` (`CANNOT_DOWNGRADE_LAST_OWNER` / `CANNOT_REVOKE_LAST_OWNER`). Explicit owner transfer requires `owner` role, fresh authentication (`issued_at` within `AXIARA_REAUTH_MAX_AGE_SECONDS`), workspace slug confirmation, and an existing target member.

## 2. Route Parity Matrix

| Route | Python FastAPI | Cloudflare Worker (`AUTHORITY_MODE=python`) | Cloudflare Worker (`AUTHORITY_MODE=edge_legacy`) |
|---|---|---|---|
| `GET /healthz`, `GET /readyz`, `GET /v1/meta` | Yes (deep cached `/readyz`) | `/health`, `/ready` (proxies `/readyz`), `/v1/meta` | `/health` reports `migration: "incomplete"` |
| `GET /v1/auth/me` | N/A | Yes (Better Auth session identity) | Yes (Better Auth session identity) |
| `POST/GET /v1/workspaces` | Yes (transactional PG) | Bridged (zero D1 reads/writes) | D1 legacy |
| `GET/POST/DELETE /v1/workspaces/{id}/memberships` | Yes (row-locked) | Bridged | 501 |
| `POST /v1/workspaces/{id}/transfer-owner` | Yes (reauth required) | Bridged | 501 |
| `POST /v1/ask` | Yes | Bridged | D1 legacy |
| `GET/POST/PATCH/DELETE /v1/conversations` | Yes | Bridged | D1 legacy |
| `POST/GET /v1/contracts`, `GET /{id}`, `GET /{id}/versions`, `POST /{id}/approve` | Yes | Bridged | Partial / 501 |
| `POST/GET /v1/runs`, `GET /{id}`, `GET /{id}/events`, `POST /{id}/cancel`, `POST /{id}/revisions` | Yes | Bridged | Partial / 501 |
| `GET /v1/claims/{id}/evidence` | Yes (includes `signature_status`) | Bridged | D1 legacy |
| `POST/GET /v1/runs/{id}/exports`, `GET /v1/artifacts/{id}/download` | Yes | Bridged | D1 legacy |
| `POST/GET /v1/sources`, `GET /{id}`, `POST /{id}/ingestions`, `GET /{id}/snapshots` | Yes | Bridged | 501 |
| `GET /v1/snapshots/{id}`, `POST /{id}/approve` | Yes | Bridged | 501 |
| `GET/PUT /v1/privacy/policy`, `POST /v1/privacy/preview`, `GET /v1/privacy/decisions` | Yes | Bridged | D1 legacy / partial |
| `GET /v1/audit-events` | Yes | Bridged | D1 legacy |
| `GET/PATCH /v1/settings`, `GET /v1/llm/config`, `POST /v1/storage/check` | Yes | Bridged | D1 legacy |
| `/v1/legacy/*` | N/A | `410 LEGACY_ROUTE_RETIRED` | N/A |

## 3. Environment Variables (Names Only — Never Commit Values)

### Python API & Worker (`AXIARA_*`)
- `AXIARA_ENV` (`development` | `test` | `staging` | `production`)
- `AXIARA_AUTH_MODE` (`auto` | `bridge` | `oidc` | `hybrid` | `dev`) — `bridge` disables bearer auth and does NOT require `AXIARA_OIDC_JWKS_URL`.
- `AXIARA_DATABASE_URL` (non-owner, `NOBYPASSRLS` application role)
- `AXIARA_MIGRATION_DATABASE_URL` (migration-only role used by Alembic)
- `AXIARA_OBJECT_STORE_BACKEND` (`b2` in staging/production)
- `AXIARA_B2_BUCKET`, `AXIARA_B2_ENDPOINT_URL`, `AXIARA_B2_KEY_ID`, `AXIARA_B2_APPLICATION_KEY`
- `AXIARA_SIGNING_SECRET`, `AXIARA_SIGNING_KEYS` (JSON map), `AXIARA_SIGNING_ACTIVE_KID`, `AXIARA_ENABLE_MANIFEST_SIGNING`
- `AXIARA_BRIDGE_ISSUER`, `AXIARA_BRIDGE_AUDIENCE`, `AXIARA_BRIDGE_ASSERTION_KEYS` (JSON map), `AXIARA_BRIDGE_ACTIVE_KID`, `AXIARA_BRIDGE_REQUIRE_REQUEST_BINDING` (`true`)
- `AXIARA_OIDC_ISSUER`, `AXIARA_OIDC_AUDIENCE`, `AXIARA_OIDC_JWKS_URL` (required only when `auth_mode` is `oidc`/`hybrid`)
- `AXIARA_REAUTH_MAX_AGE_SECONDS` (default `300`, compared against verified `auth_time` — never assertion `iat`)
- `AXIARA_ENABLE_DEV_AUTH` (`false` in staging/production)
- `AXIARA_SANDBOX_BACKEND` (`remote_runner` required in production; `subprocess_dev` dev/test only)
- `AXIARA_CHECKER_RUNNER_URL`, `AXIARA_CHECKER_RUNNER_SECRET` (>=32 chars)
- `AXIARA_PROVIDER_GATEWAY_URL` (required in production; no direct provider fallback), `AXIARA_GATEWAY_SHARED_SECRET` (distinct >=32 chars)
- `AXIARA_GATEWAY_QUOTA_BACKEND` (`postgres` required in staging/production)
- `AXIARA_LLM_RATE_LIMIT_PER_MINUTE`, `AXIARA_LLM_RATE_LIMIT_PER_DAY`
- `AXIARA_DEEPSEEK_API_KEY` (**egress-gateway container only** — rejected in production API/worker `Settings`), `AXIARA_DEEPSEEK_BASE_URL`, `AXIARA_DEEPSEEK_MODEL`
- `AXIARA_TENANT_CONCURRENCY_CAP`, `AXIARA_TENANT_MAX_QUEUED_RUNS`
- `AXIARA_REQUIRE_ACTIVE_WORKER`, `AXIARA_WORKER_HEARTBEAT_MAX_AGE_SECONDS`, `AXIARA_MAX_QUEUE_AGE_SECONDS`
- `AXIARA_STORAGE_PROBE_CACHE_SECONDS`, `AXIARA_READINESS_CACHE_SECONDS`
- `AXIARA_ALLOWED_INGESTION_HOSTS`, `AXIARA_CORS_ORIGINS`, `AXIARA_REJECT_TEST_ORIGIN_ARTIFACTS`
- `AXIARA_WORKER_TENANT_IDS` (optional allowlist pin; omit to use dynamic `axiara_active_work_tenants()` discovery)

### Cloudflare Worker (`axiara-api`)
- `AUTHORITY_MODE` (`python` for single-authority cutover; `edge_legacy` only for explicit unbridged mode)
- `PYTHON_API_ORIGIN` (`https://...`), `BRIDGE_ASSERTION_SECRET`, `BRIDGE_ACTIVE_KID`, `BRIDGE_ISSUER`, `BRIDGE_AUDIENCE`
- `BETTER_AUTH_SECRET`, `BETTER_AUTH_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`
- `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`, `B2_ENABLED`, `B2_BUCKET`, `B2_ENDPOINT`, `B2_KEY_ID`, `B2_APPLICATION_KEY`

## 4. Migrations, Reconciliation & Rollback Safety

1. **Shipped migrations are immutable.** `0001_initial_schema.py` is preserved verbatim; all follow-up schema changes live in additive forward migration `0006_production_hardening.py`.
2. **Apply migrations** (migrator role only):
   ```sh
   AXIARA_MIGRATION_DATABASE_URL="$MIG_URL" alembic upgrade head
   ```
   Ensure the non-owner `NOBYPASSRLS` application role (`axiara_app`) has:
   - `SELECT, INSERT, UPDATE, DELETE` on tenant/app tables (including `workspace_settings`, `worker_heartbeats`, `egress_quota_events`, `bridge_nonces`)
   - **NO direct table access** to `task_queue_index` (`REVOKE ALL ON TABLE task_queue_index FROM axiara_app`)
   - `EXECUTE` on `axiara_active_work_tenants(integer)`, `axiara_queue_health()`, `axiara_worker_health(integer)`
3. **Reconcile D1 export into PostgreSQL** during a read-only cutover window (dry-run first):
   ```sh
   python scripts/reconcile_d1_to_pg.py --input d1_export.json
   python scripts/reconcile_d1_to_pg.py --input d1_export.json --apply
   ```
   Legacy D1 runs are imported with `origin_authority='edge_d1_legacy'` and `approval_state='superseded'` contract wrappers so they stay visibly distinct from native Python-verified runs.
4. **Deploy separate containers** (`api`, `worker`, `checker`, `egress-gateway` via `Dockerfile` / `docker-compose.yml` or equivalent orchestrator):
   - Verify `GET /healthz` (`200`) and `GET /readyz` (`200`, `schema_version=0006_production_hardening`, `db_role=least_privilege`, `storage=ok`, `workers.status=ok`, `sandbox=ok`).
5. **Enable single-authority cutover on Worker**: set `AUTHORITY_MODE=python` together with all bridge vars. Any incomplete bridge config returns `503` instead of falling back to D1.
6. **Rollback plan**:
   - **Prefer rolling back application container tags** while keeping additive schema `0006_production_hardening` in place. Never run destructive downgrades against live evidence or nonce state.
   - If rolling back Worker traffic from `AUTHORITY_MODE=python`, do **not** merely unset `PYTHON_API_ORIGIN` during active writes; enter a brief maintenance/read-only window, reconcile any new PG writes first, then switch traffic explicitly to a coherent authority.

## 5. Deterministic Replay & Benchmarks

- **Replay a pinned run** (verifies artifact SHA-256 and re-executes the isolated checker):
  ```sh
  python -m axiara.trace.replay --tenant-id <TENANT_UUID> --run-id <RUN_UUID> \
    --expected-contract-hash <SPEC_SHA256> [--expected-snapshot-sha256 <SNAP_SHA256>]
  ```
- **Run representative algebra/SQL benchmarks** (reports false acceptances and abstentions, not just pass counts):
  ```sh
  python scripts/run_benchmarks.py
  ```

## 6. Key Rotation

- **Bridge assertion keys (`AXIARA_BRIDGE_ASSERTION_KEYS`):** add `k2` alongside `k1` on API -> switch Worker `BRIDGE_ACTIVE_KID=k2` & `BRIDGE_ASSERTION_SECRET=<k2>` -> after >155s (`MAX_TTL 120 + skew 5 + margin 30`), remove `k1`.
- **Manifest signing keys (`AXIARA_SIGNING_KEYS`):** add `k2` alongside `k1` and set `AXIARA_SIGNING_ACTIVE_KID=k2`. Prior evidence rows retain `signing_key_id='k1'` and verify strictly against retained `k1`.

## 7. Backup & Restore Drill

1. Dump PostgreSQL using a **dedicated read-only backup role with `BYPASSRLS`** (or superuser), **never** the `NOBYPASSRLS` app/migrator role (under `FORCE ROW LEVEL SECURITY`, `pg_dump` fails on forced-RLS tables as owner, and `--enable-row-security` would silently omit rows):
   ```sh
   pg_dump -Fc "$BACKUP_BYPASSRLS_URL" > axiara.dump
   ```
   Snapshot the B2 object version inventory alongside the dump.
2. Restore into an isolated DB (`pg_restore --no-owner --role axiara_migrator -d "$STAGING_MIG_URL" axiara.dump`), then reapply DML/execute grants (`REVOKE ALL ON TABLE task_queue_index FROM axiara_app`, `GRANT EXECUTE ON FUNCTION axiara_active_work_tenants(integer), axiara_queue_health(), axiara_worker_health(integer) TO axiara_app`).
3. Verify `GET /readyz`, fetch historical runs and evidence (`signature_status=signed_verified`), and execute `python -m axiara.trace.replay` to prove byte-level and verdict-level reproducibility.

## 8. Remaining Blockers Before Production Sign-Off

Verified locally in this pass (all passed against real Docker containers, real PostgreSQL 17, real B2, real NOAA, and headless Google Chrome):
- **Docker Compose isolation & smoke tests:** `postgres`, `checker`, `egress-gateway`, `api`, and `worker` all build and run cleanly (`GET /readyz` -> `200`, `schema_version=0006_production_hardening`, `db_role=least_privilege`, `workers.active=1`, `storage=ok`, `sandbox=ok`). Confirmed inside deployed `checker`: zero DB/B2/LLM/signing/bridge env vars, denied outbound TCP to `1.1.1.1:443`, `api.deepseek.com:443`, `postgres:5432`, `egress-gateway:8091`, read-only `/` & `/app`, `noexec` `/tmp`, wrong secret rejected `401`, and DuckDB `read_csv_auto('/etc/passwd')` denied. Confirmed `worker` airgapped (`1.1.1.1:443` denied) with empty `AXIARA_DEEPSEEK_API_KEY`; `egress-gateway` rejects missing secret/clearance (`403`), logs shared PG quota (`egress_quota_events`), and reaches `api.deepseek.com` with valid clearance.
- **Headless Google Chrome DOM E2E:** Real Chrome (`159.0.8154.113`) over HTTPS against the static `frontend/out` bundle + real `handleWorkerRequest` + real Better Auth (`__Secure-better-auth.session_token`, `HttpOnly`, `Secure`, zero `identityFn` mock) + Compose `api`/`postgres`/`checker` verified `/ask` AuthGate, sign-in, `/v1/ask` (`Verified`), reload persistence, `/runs/view`, `/privacy`, `/sources`, logout, and expired-session UX (`consoleErrors: []`, `pageErrors: []`, `unexpectedHttpErrors: []`, `d1VerificationRuns: 0`).
- **Live drills already verified:** Real NOAA GHCN-Daily fetch (`ACW00011604.csv.gz`, `TESTED_SNAPSHOT` + replay `MATCH`), real Backblaze B2 write/read/hash/restore/tamper/missing/outage drill (`axiara-storage-dev`), DeepSeek outage fail-closed (`PROVIDER_UNAVAILABLE`), and worker `SIGKILL` recovery (`fencing_token` 1 -> 2, stale commit rejected).

The following require remote hosting and explicit cutover approval and cannot be certified locally:
1. **Neon `axiara-staging` PG17 is now live and verified; the 4 container services still need remote deployment.** `rapid-heart-56362238` (`aws-ap-southeast-1`, PG 17.12) is at `0006_production_hardening` with least-privilege `axiara_app`, `FORCE RLS` verified, `SET LOCAL` pooler compatibility verified, `pg_advisory_xact_lock` verified, and live 4-container Compose + B2 `/readyz` returning `200 ready`. A remote container hosting target for `axiara-checker`, `axiara-egress-gateway`, `axiara-api`, and `axiara-worker` still needs to be chosen and configured with secrets. Live Cloudflare Worker `axiara-api` still has no `AUTHORITY_MODE`, `PYTHON_API_ORIGIN`, or `BRIDGE_*` bindings (returns `{"status":"ok","migration":"incomplete"}`).
2. **Live D1 -> PostgreSQL reconciliation & cutover rehearsal.** Production D1 `axiara-production` (`4f4c6bc4-2b23-4cc1-8874-56c926170c02`) schema and UUID format match `scripts/reconcile_d1_to_pg.py` (`1` user, `2` workspaces, `2` memberships, `4` contracts, `5` runs, `3` conversations, `6` messages, `4` privacy policies), but live export/cutover has NOT been executed.
3. **Production host network policy & frontend owner-transfer UI.** In `docker-compose.yml`, `api-ingress` is attached solely to `api` so Docker Engine 29 publishes `127.0.0.1:8000`; in production, firewall `api` egress strictly to B2 + allowlisted ingestion hosts (never `api.deepseek.com`). `POST /v1/workspaces/{id}/transfer-owner` exists in Python; there is no frontend modal/settings UI for it yet.
4. **Live third-party production gates.** OpenTelemetry dashboards/alerts, Google OAuth, and email verification delivery remain to be verified on live staging/production domains.
