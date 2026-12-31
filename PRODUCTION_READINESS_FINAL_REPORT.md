# Production Readiness Final Report — Axiara

**Report date:** 2026-12-31  
**Workspace:** `/Users/chipichipi/Documents/Axiara`  
**Detailed checkpoint matrix:** [PRODUCTION_READINESS_AUDIT.md](file:///Users/chipichipi/Documents/Axiara/PRODUCTION_READINESS_AUDIT.md)  
**Architecture preserved:** Python 3.11 / FastAPI / SQLAlchemy 2.0 / Alembic / PostgreSQL 17 (`FORCE RLS`) + isolated checker runner (`axiara.verify.runner_service`) + standalone egress gateway (`axiara.reason.gateway_service`) + Backblaze B2 / local object store | Cloudflare Worker (`axiara-api`, Better Auth + D1 + Sentry + Identity Bridge) | Next.js 15.5.31 static export (`frontend/`, Cloudflare Pages + Pages Functions proxy). All 70+ pre-existing uncommitted working-tree changes were preserved intact.

---

## 1. Overall Production Readiness Assessment

**Verdict: Conditionally Ready for Staging — NOT Yet Ready for Unassisted Public Production Cutover.**

All local code-level **FAIL** checkpoints discovered in the 12-phase audit have been remediated and verified in code, static analysis, security scans, builds, and browser smoke tests:

| Status | Count (of 146 checkpoints) |
|---|---|
| **PASS** | **111** |
| **PARTIAL** | **21** |
| **NEEDS VERIFICATION** | **14** |
| **FAIL** | **0** |
| **NOT APPLICABLE** | **0** |

The remaining 35 non-`PASS` items fall into three honest categories that cannot be completed purely from local code edits:
1. **Remote hosting & production cutover (requires explicit approval & cloud provisioning):** live Cloudflare Worker `axiara-api` is still in `edge_legacy` mode (`migration: "incomplete"`), the 4 Python containers are not yet deployed remotely, D1→PG reconciliation has not been run, and live Google OAuth, Better Auth transactional email, DNS/TLS, backups/restore drill, and external uptime/alerting monitors remain unverified.
2. **Operator legal/compliance sign-off:** `/legal/privacy` and `/legal/terms` are built and linked, but require real operator entity details, monitored support/privacy email, executed DPAs, and legal-counsel review.
3. **Follow-on hardening & dependency/QA tooling:** Next.js 15 `postcss` and Sentry build-time `glob` advisories require breaking version changes, `pip-audit` is not installed in `.venv`/CI, and automated Playwright/Vitest/k6 suites and scheduled retention purging are not yet implemented.

---

## 2. Completed Checkpoints (Key Fixes Verified)

- **Security & Access Control (Phases 2, 4, 5):**
  - **2.6 Protected frontend routes:** Removed `/privacy` from `AuthGate.tsx` public bypass so signed-out visitors no longer see the broken local dev-token fallback; verified in headless Chrome that `/privacy.html` renders `"Sign in to your workspace"`.
  - **4.4 Rate limiting:** Scoped `gateway.forward_chat(...)` in `axiara/api/routes/ask.py` to `rate_key=f"tenant:{ctx.tenant_id}"` (fixing cross-tenant quota sharing). Added bounded sliding-window `_StructuredApiRateLimiter` in `axiara/api/app.py` (`429 RATE_LIMITED` + `Retry-After`; default 240/min API, 30/min auth; health endpoints exempt).
  - **5.4 SQL injection hygiene:** Rewrote GHCN SQL construction in `axiara/api/routes/ask.py` using SQLGlot AST nodes (`exp.select`, `exp.Literal`, etc.), eliminating all 4 Bandit `B608` findings.
  - **5.8 & 5.1 Security headers & HSTS:** Added global security headers (CSP without `'unsafe-eval'`, HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`) in `frontend/public/_headers`; added HSTS in `staging` and `production` plus COOP/CORP in `axiara/api/app.py`; added `nosniff`, `DENY`, and `no-referrer` across `gateway_service.py`, `runner_service.py`, `cloudflare/src/*`, `frontend/functions/*`, and `frontend/lib/auth-public-proxy.ts`.
  - **5.9 Download-token keyring rotation:** Added `key_id` creation and optional `keyring` verification with `kid` lookup in `axiara/storage/signed_urls.py`, wired in `exports.py` and `evidence.py` (backward compatible with `v1` tokens; unknown `kid` rejected).
  - **5.14 & 10.8 Production config & redaction:** `axiara/config.py` and `axiara/reason/gateway_config.py` reject loopback DB URLs (`localhost`, `127.0.0.1`, `[::1]`) in `production`. `health.py` `root()` omits `web_app` and `api_docs` in `production`, and `/readyz` redacts internal fields (`db_role`, `schema_version`, `active_workers`, `auth_mode`, `storage_backend`, `freshest_age_seconds`) in `production` (retaining details in dev/test/staging) and returns `503` instead of `500` on keyring parse errors.
- **Validation, Data Integrity & Reliability (Phases 3, 4, 8):**
  - **3.6 Duplicate race handling:** Wrapped `ask-uploads` `Source` creation in `with db.begin_nested():` catching `IntegrityError` in `axiara/api/routes/ask.py`.
  - **4.1, 4.3, 8.2 Strict schemas & body caps:** Added Pydantic `ForwardChatRequest` / `ForwardProposalRequest` (`extra="forbid"`, preserving `403 GATEWAY_CLEARANCE_REQUIRED` when `clearance_token` is omitted), `128 KiB` cap, and global exception/validation handlers in `axiara/reason/gateway_service.py`; added `54 MiB` cap and security headers in `axiara/verify/runner_service.py`; added global HTTP body cap (`413 PAYLOAD_TOO_LARGE` via `Content-Length` pre-check and chunked `_bounded_receive`) in `axiara/api/app.py`; added strict `Literal` enum validation on `state`/`result_status` in `axiara/api/routes/runs.py`.
  - **4.5 Pagination:** Added backward-compatible bounded `limit`/`offset` parameters to `list_runs`, `list_contracts`, `list_conversations`, `list_sources`, `list_source_snapshots`, `list_memberships`, `list_run_exports`, `list_privacy_decisions`, and `list_audit_events`.
  - **4.6 & 8.8 Timeouts:** Added `AbortSignal.timeout` in `cloudflare/src/python-bridge.ts` (`300_000ms` for SSE, `60_000ms` for non-SSE).
  - **4.7 & 8.6 Upstream resilience:** Guarded `resp.json()` against non-JSON proxy HTML error bodies in `axiara/reason/gateway.py`, `axiara/verify/algebra/worker.py`, and `axiara/verify/sql/sandbox.py`.
  - **4.10 & 6.11 Bounded reads & client limits:** Added streaming `max_read_bytes` (`64 MiB`) cap checking `ContentLength` and 64 KiB chunks in `axiara/storage/b2_store.py`; added client-side pre-read file-size caps and `onerror` handlers on `/ask` (2 MB) and `/sources` (10 MB).
  - **Export origin integrity:** `axiara/api/routes/exports.py` now inherits the SQL snapshot `origin_kind` instead of hardcoding `"production"`.
  - **Workspace deletion API:** Added `DELETE /v1/workspaces/{workspace_id}` in `axiara/api/routes/auth.py` requiring owner role, fresh `auth_time` (`REAUTH_REQUIRED`), and `confirm_slug` (`CONFIRM_SLUG_MISMATCH`), deleting `Evidence`, `Snapshot`, `Run`, and `Artifact` before cascading `Workspace` (handling `ON DELETE RESTRICT` FKs cleanly).
- **Observability & CI (Phases 7, 9, 10):**
  - **9.2 Structured logging:** Added privacy-safe structured JSON access and unhandled-exception logging in `axiara/api/app.py` emitting `method`, `route`, `status_code`, `duration_ms`, and `correlation_id` (zero query strings, bodies, headers, or tokens).
  - **7.14 & 10.3 CI hardening:** Added `bandit -r axiara -ll` and frontend `npm run lint` to `.github/workflows/ci.yml`.
- **Frontend Error Pages, UX, A11y, SEO & Legal (Phases 1, 6, 11, 12):**
  - **1.13 & 8.1 Error pages:** Created `not-found.tsx` (`out/404.html`), `error.tsx`, and `global-error.tsx`.
  - **1.2, 1.6, 1.7, 1.9, 1.10, 1.11, 6.11 UX/A11y/Cleanup:** Replaced `window.alert()` sign-out error with inline `signOutError` banner (`session.tsx`, `AppShell.tsx`, `ask/page.tsx`); consolidated competing `Escape` keydown listeners in `WorkspaceDrawer.tsx` via refs; wrapped clipboard writes in `try/catch`; added `aria-expanded={open}` to `Disclosure` in `ask/page.tsx`; omitted `Authorization: Bearer better-auth` marker header on export downloads; removed duplicate `id="how-it-works"` in `page.tsx`; neutralized hardcoded Worker secret copy in `privacy/page.tsx`; added `disposed` unmount guard in `particle-wordmark.tsx`; fixed dead `/workspace` & `/settings` links and outdated test count in `README.md`.
  - **11.1–11.9 SEO:** Added `metadataBase`, `title.template: "%s | Axiara"`, `openGraph`, and `twitter` metadata in `layout.tsx`; moved `alternates.canonical` and `robots: index, follow` explicitly onto `/`, `/legal/privacy`, and `/legal/terms` so private/`404` routes don't inherit `/` canonical; added `noindex, nofollow` route `layout.tsx` files on `ask`, `login`, `privacy`, `sources`, `new`, `runs/view`, and `reset-password`; created static `sitemap.ts` and `robots.ts`; added static `SoftwareApplication` JSON-LD on `/`.
  - **12.3, 12.6, 12.8 Legal disclosures:** Created and linked public `/legal/privacy` and `/legal/terms` from `/` and `AuthGate` footer, disclosing strictly necessary auth cookie usage and all subprocessors (DeepSeek, Google OAuth, Cloudflare Workers/D1/Pages, Backblaze B2, Neon PostgreSQL, Better Auth Infrastructure, Sentry).

---

## 3. Remaining Non-PASS Checkpoints (Prioritized)

**`FAIL` count: 0.** Below are all 35 remaining `PARTIAL` (21) and `NEEDS VERIFICATION` (14) items:

### High Risk (5)
- **5.10 Dependency vulnerability scanning (`PARTIAL`):** `frontend` reports `postcss <=8.5.22` (1 high, 1 moderate) bundled inside `next@15.5.31` (fix requires breaking upgrade to `next@16.5.3`; `15.5.31` is the latest 15.x backport). `cloudflare` reports `glob` (3 moderate) via `@sentry/bundler-plugins` (build-time dep; fix requires breaking downgrade to `@sentry/cloudflare@11.21.0`). `pip-audit` is not installed in `.venv` or CI.
- **3.10 Backup and recovery strategy (`NEEDS VERIFICATION`):** Documented (`pg_dump -Fc` with dedicated `BYPASSRLS` backup role + B2 versioning + restore drill), but automated remote backups and restore drills have not been executed on production infrastructure.
- **10.2 Correct production environment variables (`NEEDS VERIFICATION`):** Live Worker `axiara-api` does not yet have `AUTHORITY_MODE=python`, `PYTHON_API_ORIGIN`, or `BRIDGE_*` configured.
- **10.8 Production database configuration (`NEEDS VERIFICATION`):** Neon staging (`rapid-heart-56362238`) is at `0006_production_hardening`; production cutover and D1→PG reconciliation await approval.
- **10.9 Deployment verification (`NEEDS VERIFICATION`):** Local 4-container Compose verified previously; remote single-authority production deployment not yet executed.

### Medium Risk (20)
- **2.2 / 2.3 / 2.10 Live Auth flows (`PARTIAL`):** Email verification, password reset email delivery, and Google OAuth credentials/consent screen are implemented in code but unverified on the live production domain.
- **3.11 / 12.5 Retention & full deletion UX (`PARTIAL`):** `DELETE /v1/workspaces/{workspace_id}` exists in Python API, but there is no scheduled purge job past `privacy_policies.retention_days`, no frontend workspace-deletion modal, and no Better Auth/D1 user account deletion flow.
- **5.16 SSRF DNS rebinding (`PARTIAL`):** `axiara/ingestion/ssrf.py` strictly validates scheme/port/allowlist/IPs and re-validates redirects (`follow_redirects=False`), but retains a theoretical TOCTOU DNS-rebinding window between `validate_egress_url` and `httpx` socket connect. Mitigate with egress proxy/firewall allowlist in production.
- **6.10 / 7.13 Load testing (`NEEDS VERIFICATION`):** No sustained k6/Locust load test run against remote staging capacity.
- **7.3 End-to-end tests (`PARTIAL`):** Headless Chrome smoke checks passed locally, but no committed Playwright E2E suite runs in CI.
- **9.1 Application error monitoring (`PARTIAL`):** Worker uses privacy-hardened `@sentry/cloudflare`; Python API/worker and Next.js frontend do not yet export errors to Sentry/OTel.
- **9.4 Database monitoring (`PARTIAL`):** `/readyz` checks queue/worker health, but remote Neon/PG slow-query and connection dashboards require hosting setup.
- **9.5 / 9.6 / 9.9 Uptime, alerts & resource monitoring (`NEEDS VERIFICATION`):** External uptime probes (e.g. Better Stack), alert routing (5xx, `/readyz` 503, worker heartbeat loss, queue age >300s), and container CPU/memory/OOM alerts need hosting setup.
- **10.4 Automated tests before deployment (`PARTIAL`):** CI tests push/PR; no automated CD deploy-gating pipeline is committed in the repo.
- **10.6 / 10.7 Domain, DNS & TLS (`NEEDS VERIFICATION`):** Currently on `*.pages.dev` and `*.workers.dev`; custom DNS zone and remote Python origin TLS certificate need verification upon deployment.
- **12.1 / 12.2 / 12.4 / 12.7 Legal & operator sign-off (`PARTIAL`):** Public `/legal/privacy` and `/legal/terms` contain explicit placeholders for legal entity name, governing law, verified support/privacy inbox, and require executed DPAs (DeepSeek, Cloudflare, Backblaze, Neon) + counsel review.

### Low Risk (10)
- **1.11 Accessibility (WCAG) (`PARTIAL`):** Code-level ARIA/landmark/Escape fixes applied; full automated axe/Lighthouse contrast audit not yet run on live pages.
- **6.8 Core Web Vitals (`NEEDS VERIFICATION`):** Run Lighthouse/CrUX on deployed CDN staging URL.
- **7.8 Form validation tests (`PARTIAL`):** Server-side strict schema tests pass; no committed frontend Vitest/RTL component test suite.
- **7.10 Mobile responsiveness tests (`NEEDS VERIFICATION`):** No automated viewport tests in CI.
- **7.14 / 10.3 Security scanner & CD (`PARTIAL`):** `bandit` and frontend `lint` added to CI; add `pip-audit` and CD promotion step.
- **9.3 API latency monitoring (`PARTIAL`):** `duration_ms` emitted in structured JSON logs; configure centralized p95/p99 dashboards post-deploy.
- **10.13 Hosting resource limits (`PARTIAL`):** `docker-compose.yml` sets `pids_limit: 64`, `mem_limit: 768m`, `cpus: 1.0` on `checker`; add matching limits for `api`, `worker`, and `egress-gateway` in the production orchestrator.
- **11.10 Search engine indexing (`NEEDS VERIFICATION`):** Submit `sitemap.xml` to Google Search Console / Bing Webmaster after finalizing live domain.

---

## 4. Security Vulnerabilities Discovered and Fixed

1. **Cross-tenant LLM chat quota exhaustion (`axiara/api/routes/ask.py`)** — `gateway.forward_chat(...)` omitted `rate_key`, causing all tenants to share one global DeepSeek rate bucket. **Fix:** Passed `rate_key=f"tenant:{ctx.tenant_id}"`. **Test:** `tests/security/test_production_readiness_fixes.py`.
2. **Missing global security headers & CSP (`frontend/public/_headers`, `gateway_service.py`, `runner_service.py`, `cloudflare/src/*`, `frontend/functions/*`)** — `_headers` only covered `/reset-password*`; internal services and several Worker routes omitted `nosniff`, `DENY`, `no-referrer`, and staging HSTS. **Fix:** Added full header coverage everywhere and CSP (no `'unsafe-eval'`) globally on Pages; verified 0 CSP errors in headless Chrome.
3. **Unauthenticated route bypass exposing dev-token login UI (`frontend/src/components/AuthGate.tsx`)** — `/privacy` (an authenticated workspace page) bypassed `AuthGate`, rendering a broken local dev-token form in production. **Fix:** Removed `/privacy` from public bypass; created separate public `/legal/privacy` and `/legal/terms`.
4. **4 Bandit `B608` SQL-construction warnings (`axiara/api/routes/ask.py`)** — GHCN queries used guarded f-strings. **Fix:** Refactored to SQLGlot AST nodes (`exp.select`, `exp.Literal`, etc.). `bandit -r axiara -ll` now reports **0 Medium, 0 High, 0 `#nosec`**.
5. **Missing HTTP body size caps & API rate limiting (`axiara/api/app.py`, `gateway_service.py`, `runner_service.py`)** — No global HTTP request cap or FastAPI mutation limiter. **Fix:** Added `413 PAYLOAD_TOO_LARGE` middleware (checking `Content-Length` and chunked stream reads) and bounded sliding-window rate limiter (`429 RATE_LIMITED` + `Retry-After`).
6. **Untyped egress gateway payloads (`axiara/reason/gateway_service.py`)** — Raw `dict[str, Any]` inputs lacked schema bounds. **Fix:** Replaced with strict Pydantic `ForwardChatRequest` / `ForwardProposalRequest` (`extra="forbid"`), while preserving `403 GATEWAY_CLEARANCE_REQUIRED` when `clearance_token` is omitted.
7. **Loopback database URLs allowed in production (`axiara/config.py`, `axiara/reason/gateway_config.py`)** — Production config did not reject `localhost` / `127.0.0.1` / `[::1]` database URLs. **Fix:** Added explicit loopback rejection in `production`.
8. **Sensitive internal details exposed on production `root()` / `/readyz` (`axiara/api/routes/health.py`)** — Production `root()` leaked `http://127.0.0.1:3000` and `/docs`; `/readyz` exposed `db_role`, `schema_version`, and worker metadata and could `500` on malformed keyrings. **Fix:** Redacted production fields and wrapped keyring parsing to return `503`.
9. **Static single-key signed download URLs (`axiara/storage/signed_urls.py`, `exports.py`, `evidence.py`)** — Hardcoded `v1` signing key prevented zero-downtime rotation. **Fix:** Added `key_id` emission and keyring `kid` verification.
10. **Export `origin_kind` mislabeling (`axiara/api/routes/exports.py`)** — SQL exports hardcoded `"production"` rather than inheriting snapshot origin. **Fix:** Preserved source snapshot `origin_kind`.
11. **Unbounded object-store reads & missing frontend file-size caps (`axiara/storage/b2_store.py`, `ask/page.tsx`, `sources/page.tsx`)** — **Fix:** Added `64 MiB` streaming read cap and client-side pre-read `2 MB` / `10 MB` guards.

---

## 5. Tests Executed and Actual Results

| Check / Suite | Result | Notes |
|---|---|---|
| `.venv/bin/ruff check axiara tests migrations` | **PASS** | `All checks passed!` |
| `.venv/bin/mypy axiara` | **PASS** | `Success: no issues found in 91 source files` |
| `.venv/bin/bandit -r axiara -ll` | **PASS** | `No issues identified.` (15,284 LOC, 0 Medium, 0 High, 0 `#nosec`, 12 Low informational) |
| `.venv/bin/pytest -q tests/security/test_production_readiness_fixes.py tests/security/test_review_gaps.py` | **PASS** | `18 passed, 1 warning in 17.76s` (`StarletteDeprecationWarning` on `httpx`/`testclient`) |
| `.venv/bin/pytest -q` (full suite) | **PASS** | `227 passed, 1 warning in 146.29s` (against PostgreSQL 17 with `FORCE RLS`; `StarletteDeprecationWarning` on `httpx`/`testclient`) |
| `cd cloudflare && npm run typecheck && npm test` | **PASS** | `43 pass, 0 fail in 566ms` |
| `cd frontend && npm run typecheck && npm run lint && CF_PAGES_BUILD=1 npm run build` | **PASS** | 0 errors; 16/16 static pages exported cleanly (`out/robots.txt`, `out/sitemap.xml`, `out/_headers`, `out/404.html`, `out/legal/privacy.html`, `out/legal/terms.html` verified; benign Next.js lockfile root warning for `/Users/chipichipi/pnpm-lock.yaml`) |
| Headless Google Chrome smoke + CSP test (`frontend/out`) | **PASS** | `rc=0`, `console: []`, 0 CSP/JS errors across `/`, `/legal/privacy.html`, `/legal/terms.html`, `/privacy.html`, `/login.html`; `/` has `how-it-works count: 1`; `/privacy.html` renders `"Sign in to your workspace"` |
| `cd frontend && npm audit --omit=dev --audit-level=low` | **WARN** | 2 advisories (1 high, 1 moderate): `postcss <=8.5.22` bundled inside `next@15.5.31` (fix requires breaking `next@16.5.3`) |
| `cd cloudflare && npm audit --omit=dev --audit-level=low` | **WARN** | 3 moderate: `glob` via `@sentry/bundler-plugins` (build-time dep; fix requires breaking downgrade) |
| `pip-audit` | **SKIPPED** | Tool not installed in `.venv` |
| Playwright CI suite / Vitest / k6 load test / live Lighthouse | **SKIPPED** | Not present in repo or require live deployed staging URL |

---

## 6. Performance Improvements & Bundle Metrics

- **Bounded contract-version traversal (`axiara/api/routes/contracts.py`):** Replaced full-tenant table scan in `list_contract_versions` with bounded iterative ancestor/descendant queries (max 64 up, max 100 versions).
- **Pagination across 9 list endpoints:** Prevents unbounded JSON serialization and DB reads as tenant history grows.
- **Immutable static asset caching (`frontend/public/_headers`):** `Cache-Control: public, max-age=31536000, immutable` on `/_next/static/*`.
- **Memory leak & unbounded buffer fixes:** Added `disposed` guard on `document.fonts?.ready.then(...)` and `ResizeObserver` in `particle-wordmark.tsx`; added streaming 64 KiB chunk reads capped at `64 MiB` in `b2_store.py`.
- **Measured Next.js static export bundle sizes (`CF_PAGES_BUILD=1 npm run build`):**
  - Shared JS: `103 kB`
  - `/`: `12.9 kB` (`119 kB` First Load JS)
  - `/ask`: `20 kB` (`126 kB` FLJS)
  - `/runs/view`: `7.66 kB` (`130 kB` FLJS)
  - `/sources`: `5.26 kB` (`127 kB` FLJS)
  - `/new`: `6.26 kB` (`122 kB` FLJS)
  - `/privacy`: `4.36 kB` (`127 kB` FLJS)
  - `/reset-password`: `2.02 kB` (`108 kB` FLJS)
  - `/legal/privacy` & `/legal/terms`: `167 B` (`106 kB` FLJS)
  - `/login` & `/_not-found`: `150 B` (`103 kB` FLJS)
- **Latency instrumentation:** Structured JSON access logs now emit `duration_ms` on every Python API request without recording sensitive data.

---

## 7. Environment Variables Required for Deployment (Names Only — Never Values)

### Python API & Worker (`axiara/config.py`)
- **Core / DB:** `AXIARA_ENV`, `AXIARA_LOG_LEVEL`, `AXIARA_DATABASE_URL`, `AXIARA_MIGRATION_DATABASE_URL` (migration job only — never on runtime API/worker), `AXIARA_DB_POOL_SIZE`, `AXIARA_DB_MAX_OVERFLOW`
- **Object Storage:** `AXIARA_OBJECT_STORE_BACKEND`, `AXIARA_OBJECT_STORE_DIR` (local/dev), `AXIARA_B2_BUCKET`, `AXIARA_B2_ENDPOINT_URL`, `AXIARA_B2_KEY_ID`, `AXIARA_B2_APPLICATION_KEY`
- **Signing & Crypto:** `AXIARA_SIGNING_SECRET`, `AXIARA_SIGNING_KEYS`, `AXIARA_SIGNING_ACTIVE_KID`, `AXIARA_ENABLE_MANIFEST_SIGNING`
- **Auth & Identity Bridge:** `AXIARA_AUTH_MODE`, `AXIARA_OIDC_ISSUER`, `AXIARA_OIDC_AUDIENCE`, `AXIARA_OIDC_JWKS_URL`, `AXIARA_BRIDGE_ISSUER`, `AXIARA_BRIDGE_AUDIENCE`, `AXIARA_BRIDGE_ASSERTION_KEYS`, `AXIARA_BRIDGE_ACTIVE_KID`, `AXIARA_BRIDGE_REQUIRE_REQUEST_BINDING`, `AXIARA_REAUTH_MAX_AGE_SECONDS`, `AXIARA_DEV_JWT_SECRET` (dev/test only), `AXIARA_ENABLE_DEV_AUTH` (must be `false` in staging/prod)
- **Internal Service URLs & Secrets:** `AXIARA_SANDBOX_BACKEND`, `AXIARA_CHECKER_RUNNER_URL`, `AXIARA_CHECKER_RUNNER_SECRET`, `AXIARA_CHECKER_RUNNER_TIMEOUT_SECONDS`, `AXIARA_PROVIDER_GATEWAY_URL`, `AXIARA_GATEWAY_SHARED_SECRET`, `AXIARA_GATEWAY_QUOTA_BACKEND`
- **LLM & Limits:** `AXIARA_DEEPSEEK_API_KEY` (leave unset on API container when `egress-gateway` is deployed), `AXIARA_DEEPSEEK_BASE_URL`, `AXIARA_DEEPSEEK_MODEL`, `AXIARA_DEEPSEEK_TIMEOUT_SECONDS`, `AXIARA_DEEPSEEK_MAX_OUTPUT_TOKENS`, `AXIARA_DEEPSEEK_MAX_RETRIES`, `AXIARA_LLM_RATE_LIMIT_PER_MINUTE`, `AXIARA_LLM_RATE_LIMIT_PER_DAY`, `AXIARA_SOLVER_TIMEOUT_SECONDS`, `AXIARA_SQL_TIMEOUT_SECONDS`, `AXIARA_WORKER_MEMORY_MB`, `AXIARA_MAX_REPAIR_CYCLES`, `AXIARA_TENANT_CONCURRENCY_CAP`, `AXIARA_TENANT_MAX_QUEUED_RUNS`, `AXIARA_LEASE_DURATION_SECONDS`, `AXIARA_MAX_INGESTION_BYTES`, `AXIARA_MAX_REQUEST_BYTES`, `AXIARA_API_RATE_LIMIT_PER_MINUTE`, `AXIARA_API_AUTH_RATE_LIMIT_PER_MINUTE`, `AXIARA_API_RATE_LIMIT_ENABLED`
- **Readiness / Ingestion / CORS:** `AXIARA_REQUIRE_ACTIVE_WORKER`, `AXIARA_READINESS_CACHE_SECONDS`, `AXIARA_STORAGE_PROBE_CACHE_SECONDS`, `AXIARA_WORKER_HEARTBEAT_MAX_AGE_SECONDS`, `AXIARA_MAX_QUEUE_AGE_SECONDS`, `AXIARA_ALLOWED_INGESTION_HOSTS`, `AXIARA_CORS_ORIGINS`, `AXIARA_REJECT_TEST_ORIGIN_ARTIFACTS`

### Standalone Egress Gateway (`axiara/reason/gateway_config.py`)
`AXIARA_ENV`, `AXIARA_DATABASE_URL`, `AXIARA_GATEWAY_QUOTA_BACKEND`, `AXIARA_GATEWAY_SHARED_SECRET`, `AXIARA_LLM_RATE_LIMIT_PER_MINUTE`, `AXIARA_LLM_RATE_LIMIT_PER_DAY`, `AXIARA_DEEPSEEK_API_KEY`, `AXIARA_DEEPSEEK_BASE_URL`, `AXIARA_DEEPSEEK_MODEL`, `AXIARA_DEEPSEEK_TIMEOUT_SECONDS`, `AXIARA_DEEPSEEK_MAX_OUTPUT_TOKENS`, `AXIARA_DEEPSEEK_MAX_RETRIES`

### Isolated Checker Runner (`axiara/verify/runner_service.py`)
`AXIARA_CHECKER_RUNNER_SECRET`

### Cloudflare Worker (`axiara-api`)
- **Bindings / Mode:** `DB` (D1), `AUTHORITY_MODE`, `PYTHON_API_ORIGIN`
- **Auth & Bridge:** `BETTER_AUTH_SECRET`, `BETTER_AUTH_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `BRIDGE_ISSUER`, `BRIDGE_AUDIENCE`, `BRIDGE_ACTIVE_KID`, `BRIDGE_ASSERTION_SECRET`
- **Observability:** `SENTRY_DSN`, `SENTRY_ENVIRONMENT`, `SENTRY_TRACES_SAMPLE_RATE`
- **Legacy-only (remove after Python cutover if unused):** `B2_ENABLED`, `B2_BUCKET`, `B2_ENDPOINT`, `B2_KEY_ID`, `B2_APPLICATION_KEY`, `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`

### Frontend (`frontend/` & Pages Functions)
- `NEXT_PUBLIC_AXIARA_AUTH_MODE`, `NEXT_PUBLIC_SITE_URL` (optional canonical override), `API_ORIGIN` (Pages Function runtime binding)

---

## 8. Infrastructure and Deployment Requirements

1. **4 isolated runtime containers:**
   - `api` (FastAPI): public HTTPS ingress only via Cloudflare Worker bridge; egress restricted to PostgreSQL, private B2, `checker`, `egress-gateway`, and allowlisted ingestion hosts (**block direct egress to `api.deepseek.com`**).
   - `worker` (`axiara.workflow.worker_main`): no inbound public port; shares DB/B2/checker/gateway access with `api`.
   - `checker` (`axiara.verify.runner_service`): internal-only network, zero internet/DB/B2/LLM credentials, read-only rootfs, `pids_limit`, `mem_limit`, and `cpus` limits.
   - `egress-gateway` (`axiara.reason.gateway_service`): sole holder of `AXIARA_DEEPSEEK_API_KEY`, outbound egress to `api.deepseek.com` + DB quota table only.
2. **PostgreSQL 17:** Separate `axiara_migrator` role (migrations only) from `NOBYPASSRLS` runtime `axiara_app` role (exclude `alembic_version` write grants in production — `tests/conftest.py:66` grants it only in test DB), plus a dedicated `BYPASSRLS` backup role for `pg_dump -Fc` and automated PITR.
3. **Object storage:** Private Backblaze B2 bucket with versioning/lifecycle enabled and least-privilege app key scoped to that bucket.
4. **Cloudflare Worker cutover:** Configure `AUTHORITY_MODE=python`, `PYTHON_API_ORIGIN`, and `BRIDGE_*` secrets in sync with Python `AXIARA_BRIDGE_*` keyring; reconcile D1→PG via `scripts/reconcile_d1_to_pg.py` before switching traffic.
5. **Monitoring & alerting:** Ship structured JSON stdout logs from `api`/`worker` to centralized collector; configure Better Stack / uptime probes on `/healthz`, `/readyz`, `/health`, `/ready`; alert on 5xx spikes, `/readyz` 503, worker heartbeat loss, queue age >300s, and container OOM; wire Python/frontend Sentry DSNs when approved.
6. **DNS / TLS:** Attach custom domain (if replacing `*.pages.dev` / `*.workers.dev`), update `PUBLIC_ORIGIN` / `NEXT_PUBLIC_SITE_URL` / `AXIARA_CORS_ORIGINS` / Google OAuth redirect URIs, and verify TLS + HSTS end-to-end.

---

## 9. Known Limitations

- **Dependency advisories (unpatched without breaking jumps):** `next@15.5.31` bundles `postcss <=8.5.22`; `@sentry/cloudflare` pulls build-time `glob` advisory.
- **CSP `'unsafe-inline'`:** Next.js static export (`output: "export"`) requires `'unsafe-inline'` for `script-src` and `style-src` (no `'unsafe-eval'` is used). Moving to nonce-based CSP requires migrating off static export.
- **In-process API rate limiter:** `_StructuredApiRateLimiter` in `axiara/api/app.py` protects single-replica deployments cleanly; multi-replica horizontal scaling should back it with shared Redis or PostgreSQL.
- **Intentional Ask auto-approval:** `/v1/ask` auto-approves its own generated contract/snapshot under `RUN_CREATE` for interactive UX (analysts bypass separate `SNAPSHOT_APPROVE` only for Ask uploads).
- **`execute_sync=True` concurrency:** Async queued runs enforce `tenant_max_queued_runs`, whereas `submit_run(..., execute_sync=True)` relies on API rate limiting rather than `tenant_concurrency_cap`.
- **`WorkspaceSettings.llm_model`:** Validated and persisted in `axiara/api/routes/settings.py`, but not yet wired into `axiara/api/routes/ask.py` when forwarding chat.
- **DNS rebinding TOCTOU window:** Residual window between `validate_egress_url(..., resolve_dns=True)` and `httpx` socket connect during ingestion fetches (`axiara/ingestion/ssrf.py`).
- **Retention & account deletion gaps:** No scheduled background job purges blobs/runs past `privacy_policies.retention_days`; no frontend modal for `DELETE /v1/workspaces/{workspace_id}` or Better Auth/D1 self-service account deletion yet.
- **Legal placeholders:** `/legal/privacy` and `/legal/terms` explicitly flag operator entity, governing law, DPAs, and monitored email inbox for completion before public launch.
- **No committed Playwright / Vitest / k6 CI jobs** and `pip-audit` not installed in `.venv`.
- **Harmless Next.js build warning:** Detects `/Users/chipichipi/pnpm-lock.yaml` above `frontend/package-lock.json` on this local machine.

---

## 10. Final Deployment Recommendation

**Do NOT promote directly to unassisted public production yet.** Follow this exact go-live gate sequence:

1. **Provision & deploy remote staging/prod infrastructure** (4 isolated containers with resource limits, PG17 `NOBYPASSRLS` + `migrator` + `BYPASSRLS` backup role, private B2, firewall `api` egress away from DeepSeek).
2. **Complete secrets, backup drill & D1→PG reconciliation** (dry-run then approved cutover via `scripts/reconcile_d1_to_pg.py`; verify automated backups and test restore into a scratch database).
3. **Flip Cloudflare Worker `axiara-api` to `AUTHORITY_MODE=python`** with matching `BRIDGE_*` keys and verify `/healthz`, `/readyz`, `/health`, `/ready`, live Google OAuth, live verification email, and live password reset email.
4. **Configure observability & run pre-launch QA** (uptime probes + alerts, centralized JSON log ingestion, `pip-audit` in CI, k6 load test, Lighthouse/axe audit, and mobile/cross-browser smoke pass).
5. **Finalize legal & operator details** (replace placeholders in `/legal/privacy` and `/legal/terms`, execute vendor DPAs, complete legal review, submit `sitemap.xml` on the final domain).
6. **Plan follow-up sprint:** upgrade to `next@16` (clearing `postcss` advisory), add scheduled retention purge worker, build workspace-deletion UI modal & Better Auth user deletion flow, wire `WorkspaceSettings.llm_model` in `ask.py`, migrate API rate limiter to shared store before scaling past 1 replica, and commit Playwright E2E checks in CI.
