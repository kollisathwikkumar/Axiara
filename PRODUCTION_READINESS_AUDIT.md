# Production Readiness Audit — Axiara

**Audit date:** 2026-12-31 (updated post-fix)  
**Workspace:** `/Users/chipichipi/Documents/Axiara`  
**Stack preserved:** Python 3.11 + FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL 17 (FORCE RLS) + Backblaze B2 / local object store + isolated checker runner (`axiara.verify.runner_service`) + standalone egress gateway (`axiara.reason.gateway_service`) | Cloudflare Worker (`axiara-api`, Better Auth + D1 + Sentry + Identity Bridge) | Next.js 15.5.31 static export (`frontend/`, Cloudflare Pages + Pages Functions proxy).

## Baseline Verification Results (Pre-Fix)

| Command | Result |
|---|---|
| `.venv/bin/ruff check axiara tests migrations` | PASS (`All checks passed!`) |
| `.venv/bin/mypy axiara` | PASS (`Success: no issues found in 91 source files`) |
| `.venv/bin/bandit -r axiara -ll` | FAIL/WARN (4 Medium, Low-confidence `B608` findings in `axiara/api/routes/ask.py:466,493,499,506`) |
| `.venv/bin/pytest -q` | PASS (`214 passed, 1 warning in 132.34s`) |
| `cd frontend && npm run typecheck && npm run lint` | PASS (0 errors) |
| `cd frontend && npm audit --omit=dev --audit-level=low` | WARN (2 vulnerabilities: 1 moderate, 1 high — `postcss <=8.5.22` bundled inside `next@15.5.31`; fix requires breaking upgrade to `next@16.5.3`) |
| `cd cloudflare && npm run typecheck && npm test` | PASS (`43 pass, 0 fail`) |
| `cd cloudflare && npm audit --omit=dev --audit-level=low` | WARN (3 moderate — `glob` via `@sentry/bundler-plugins` -> `@sentry/cloudflare`; build-time dependency, fix requires breaking downgrade) |
| `git ls-files` secrets scan | PASS (only `.env.example` tracked; `.env` and `.env.neon.staging` are gitignored and mode `0600`) |
| Dangerous sink grep (`dangerouslySetInnerHTML`, `innerHTML`, `eval(`, `new Function`, `localStorage` token) | PASS (0 hits; only Z3 `model.eval()` in `checker.py` and doc comment in `parser.py`) |

## Post-Fix Verification Summary

| Command | Result |
|---|---|
| `.venv/bin/ruff check axiara tests migrations` | PASS (`All checks passed!`) |
| `.venv/bin/mypy axiara` | PASS (`Success: no issues found in 91 source files`) |
| `.venv/bin/bandit -r axiara -ll` | PASS (`No issues identified.`, 15,284 LOC, Medium: 0, High: 0, `#nosec`: 0; 12 Low informational) |
| `.venv/bin/pytest -q tests/security/test_production_readiness_fixes.py tests/security/test_review_gaps.py` | PASS (`18 passed, 1 warning in 17.76s`) |
| `.venv/bin/pytest -q` (full suite) | PASS (`227 passed, 1 warning in 146.29s`, `StarletteDeprecationWarning` on `httpx`/`testclient`) |
| `cd cloudflare && npm run typecheck && npm test` | PASS (`43 pass, 0 fail in 566ms`) |
| `cd frontend && npm run typecheck && npm run lint && CF_PAGES_BUILD=1 npm run build` | PASS (0 errors; 16/16 static pages exported cleanly) |
| Headless Google Chrome smoke + CSP simulation (`frontend/out`) | PASS (`console: []`, 0 CSP/JS errors across `/`, `/legal/privacy.html`, `/legal/terms.html`, `/privacy.html`, `/login.html`) |

---

## Executive Architecture Summary

- **Frontend (`frontend/`):** Next.js 15.5.31 (React 19, Tailwind CSS v4, TanStack Query v5, self-hosted Inter & JetBrains Mono via `@fontsource-variable/*`). Deployed as static export (`CF_PAGES_BUILD=1`) on Cloudflare Pages with same-origin Pages Functions (`frontend/functions/api/backend/[[path]].ts`, `frontend/functions/api/auth/[[path]].ts`, `frontend/functions/api/auth/dash/[[path]].ts`).
- **Edge Identity & Bridge (`cloudflare/`):** Cloudflare Worker `axiara-api` running Better Auth (`better-auth` + `@better-auth/infra` + D1 `axiara-production`) and Sentry (`@sentry/cloudflare`, privacy-hardened `dataCollection: false`). Supports `AUTHORITY_MODE=python` (signed `X-Axiara-Assertion` bridge with zero D1 business reads) and `edge_legacy` (partial D1 verifier). **Live Worker is still in `edge_legacy` (`migration: "incomplete"`) pending remote Python container hosting and explicit cutover approval** (per `docs/OPERATIONS_AND_DEPLOYMENT.md`).
- **Backend (`axiara/`):** FastAPI API, leased worker (`axiara.workflow.worker_main`), isolated checker runner (`axiara.verify.runner_service`), and standalone egress gateway (`axiara.reason.gateway_service`). PostgreSQL 17 with non-owner `NOBYPASSRLS` runtime role, transaction-local `SET LOCAL` RLS (`app.tenant_id`, `app.actor_id`), and `FORCE ROW LEVEL SECURITY` on all 21 tenant-scoped tables.
- **Uncommitted workspace changes:** 70+ modified/untracked files exist in the working tree from prior hardening passes; all are preserved intact.

---

## Status Legend

- **PASS** — Verified and working with code/test evidence.
- **FAIL** — Missing or broken.
- **PARTIAL** — Implemented but incomplete or missing coverage/hardening.
- **NOT APPLICABLE** — Not relevant to this project.
- **NEEDS VERIFICATION** — Cannot establish correctness from local evidence alone (e.g., live production DNS/SSL/OAuth/email/hosting).

---

## PHASE 1 — FRONTEND & UI/UX

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 1.1 | Responsive design across mobile, tablet and desktop | PASS | Low | Responsive Tailwind breakpoints across `page.tsx`, `ask/page.tsx`, `ruixen-moon-chat.tsx` (`min-h-[100svh]`, `sm:`, `md:`, `lg:`), `WorkspaceDrawer.tsx` (`w-[min(390px,calc(100vw-24px))]`), `sign-in.tsx`. Previously verified in headless Chrome (`docs/OPERATIONS_AND_DEPLOYMENT.md`). | Verify newly added error/legal pages at mobile & desktop widths. |
| 1.2 | Cross-browser compatibility | PASS | Low | Standard CSS/Tailwind, `prefers-reduced-motion`, `prefers-reduced-transparency`, WebGL fallback (`noGL`). Clipboard writes in `ask/page.tsx`, `runs/view/page.tsx`, and `WorkspaceDrawer.tsx` are wrapped in `try/catch` for restricted browsers. | Optional: run automated Safari/Firefox smoke checks on live staging. |
| 1.3 | Consistent typography, spacing and design system | PASS | Low | `globals.css` defines unified palette CSS variables (`--bg`, `--surface`, `--ink`, `--accent`, semantic status colors), self-hosted variable fonts (`Inter`, `JetBrains Mono`) in `layout.tsx`. | None required. |
| 1.4 | Proper loading states | PASS | Low | Loading UI in `AuthGate.tsx`, `AppShell.tsx`, `ask/page.tsx` (`CHECK_STAGES`, `restoringConversation`), `privacy/page.tsx`, `sources/page.tsx`, `runs/view/page.tsx`, `WorkspaceDrawer.tsx`. | None required. |
| 1.5 | Proper empty states | PASS | Low | Empty states in `WorkspaceDrawer.tsx`, `privacy/page.tsx`, `sources/page.tsx`, `runs/view/page.tsx`. | None required. |
| 1.6 | Proper success and error states | PASS | Low | Replaced `window.alert()` on sign-out failure in `session.tsx`, `AppShell.tsx`, and `ask/page.tsx` with inline `signOutError` state/dismissible banner. Client file-size checks added on `/ask` (2 MB) and `/sources` (10 MB). | None required. |
| 1.7 | Form validation and meaningful error messages | PASS | Low | Client validation in `sign-in.tsx`, `reset-password/page.tsx`, `sources/page.tsx`, `new/page.tsx`, `AppShell.tsx`. Added pre-read file-size limits + `onerror` handlers in `ask/page.tsx` and `sources/page.tsx`; replaced hardcoded Cloudflare Worker secret text in `privacy/page.tsx` with neutral admin copy. | None required. |
| 1.8 | No broken buttons, links or navigation | PASS | Low | Removed `/privacy` from `AuthGate.tsx` public bypass; added public `/legal/privacy` and `/legal/terms` routes linked from `/` and `AuthGate` footer; fixed dead `/workspace` & `/settings` links in `README.md`. | None required. |
| 1.9 | No unnecessary console errors or warnings | PASS | Low | Removed duplicate outer `id="how-it-works"` wrapper in `page.tsx` (count `1` in `out/index.html`); omitted `Authorization: Bearer better-auth` header on export downloads in `ask/page.tsx` and `runs/view/page.tsx`. Headless Chrome reported `console: []` on `/`, `/legal/privacy.html`, `/legal/terms.html`, `/privacy.html`, `/login.html`. | None required. |
| 1.10 | Accessible keyboard navigation | PASS | Low | Consolidated competing `Escape` listeners in `WorkspaceDrawer.tsx` into one handler using refs so inline rename/delete cancels before closing drawer. Focus trap active in `WorkspaceDrawer.tsx`. | None required. |
| 1.11 | Accessibility checks (WCAG) | PARTIAL | Low | Added `aria-expanded={open}` to `Disclosure` in `ask/page.tsx`, fixed duplicate `id="how-it-works"`, consolidated Escape handling, landmarks/ARIA labels in place. Full automated axe/WCAG contrast audit not yet executed on live pages. | Run Lighthouse/axe accessibility audit on deployed staging URL. |
| 1.12 | Proper image optimization and lazy loading | PASS | Low | Assets in `frontend/public/` are already compact (`axiara-ask-bg.jpg` 117K, `axiara-hero.jpg` 137K, `axiara-logo.png` 88K, `icon.png` 27K). `output: "export"` disables Next.js runtime optimizer (`images: { unoptimized: true }`). | Optional: add `decoding="async"` on non-critical decorative images. |
| 1.13 | Proper 404 and 500 pages | PASS | Low | Added styled `frontend/src/app/not-found.tsx` (`out/404.html`), `error.tsx`, and `global-error.tsx` matching Axiara's design system. | None required. |
| 1.14 | No horizontal overflow or layout breaking | PASS | Low | `overflow-hidden` / `overflow-x-auto` on tables, `min-w-0` on flex/grid children, `break-all` on hashes/IDs, `break-words` on formulas. | Re-verify after adding error/legal pages. |

---

## PHASE 2 — AUTHENTICATION & AUTHORIZATION

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 2.1 | Secure registration and login | PASS | Low | `cloudflare/src/auth.ts` uses Better Auth with `minPasswordLength: 12`, `maxPasswordLength: 128`, `requireEmailVerification: true`, `autoSignIn: false`, invite activation with SHA-256 hashed one-time tokens. | Keep email delivery tested in live staging. |
| 2.2 | Email verification | PARTIAL | Medium | Implemented in `cloudflare/src/auth.ts:36-46` and `frontend/lib/auth-public-proxy.ts` via Better Auth Infra `verify-email` template. Live delivery unverified per `docs/OPERATIONS_AND_DEPLOYMENT.md`. | Verify live email delivery on production domain before sign-off. |
| 2.3 | Password reset and recovery | PARTIAL | Medium | Implemented in `cloudflare/src/auth.ts:27-35`, `frontend/src/components/PasswordResetRequest.tsx`, `frontend/src/app/reset-password/page.tsx` (`revokeSessionsOnPasswordReset: true`, `resetPasswordTokenExpiresIn: 3600`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`). Live delivery unverified. | Verify live reset email delivery on production domain. |
| 2.4 | Secure session management | PASS | Low | Better Auth stores sessions in D1 with `HttpOnly` + `Secure` cookies (`useSecureCookies: true`). Frontend `sessionStorage` stores only marker `"better-auth"` in production mode. Bridge mints <=120s HKDF+HS256 assertions bound to method, path+query, workspace, body SHA-256, and `auth_time`. | Maintain bridge key rotation procedure. |
| 2.5 | Session expiration and logout | PASS | Low | `POST /api/auth/sign-out` clears server session; `session.tsx` clears QueryClient cache & `sessionStorage`. Reauth checked via genuine `auth_time` (never assertion `iat`) in `axiara/api/routes/auth.py:216`. | Fix `window.alert()` UX in `session.tsx`. |
| 2.6 | Protected frontend routes | PASS | Low | Removed `/privacy` from `AuthGate.tsx` public bypass; verified in headless Chrome that signed-out `/privacy.html` renders `"Sign in to your workspace"` (no dev-token fallback). Only `/`, `/login`, `/reset-password`, and `/legal/*` are public. | None required. |
| 2.7 | Backend authorization checks | PASS | Low | Every FastAPI route uses `get_tenant_context` + `require_permission(ctx.role, Permission.*)`. Verified in `tests/security/` and `tests/integration/test_production_workflows.py`. `auth.py` checks `workspace_id != ctx.tenant_id`. Minor status code quirk: `CANNOT_MODIFY_OWNER` returns `409` (asserted in existing test `test_audit_regressions.py:253`, preserved for contract stability). | Keep existing status code contract; document clearly. |
| 2.8 | Role-based access control (RBAC) | PASS | Low | `axiara/auth/policy.py` defines 5 roles (`owner`, `admin`, `reviewer`, `analyst`, `viewer`) and 17 granular permissions; workspace-row-locked ownership mutations with last-owner guard and explicit `transfer-owner`. Note: `/v1/ask` auto-approves its own generated contract/snapshot under `RUN_CREATE` (documented intentional UX for interactive Ask; analysts can bypass separate `SNAPSHOT_APPROVE` gate solely on Ask uploads). | Document Ask auto-approval boundary clearly; add frontend owner-transfer UI later if desired. |
| 2.9 | Prevent users from accessing other users' data | PASS | Low | PostgreSQL 17 `FORCE ROW LEVEL SECURITY` on all 21 tenant-scoped tables, `NOBYPASSRLS` runtime role, transaction-local `set_config(..., true)`, conversations scoped by `(tenant_id, user_id)`, signed artifact download tokens bound to `(tenant_id, artifact_id, content_hash, user_id)`. Verified by `pytest` (214 passing). | Maintain RLS verification on every migration. |
| 2.10 | OAuth security | PARTIAL | Medium | `cloudflare/src/auth.ts:190` hardcodes provider `"google"`, fixed `callbackURL`/`errorCallbackURL`, rejects untrusted origins; `auth-public-proxy.ts` sanitizes redirects to `PUBLIC_ORIGIN` only. Google OAuth credentials and consent screen remain unverified on live production. | Verify Google OAuth end-to-end once credentials are configured in Cloudflare. |
| 2.11 | Secure cookie configuration | PASS | Low | Better Auth `useSecureCookies: true` (`__Secure-better-auth.session_token`, `HttpOnly`, `Secure`, `SameSite=Lax` default); Pages proxy forwards only matching `better-auth` cookies and strips `Set-Cookie` on `/api/auth/dash/*`. | Keep `Origin` CSRF validation active on all mutations. |
| 2.12 | Protection against brute-force login attempts | PASS | Low | Better Auth DB-backed rate limits in `cloudflare/src/auth.ts`: `/sign-in/email` (5/60s), `/sign-up/email` (5/300s), `/send-verification-email` (5/300s), `/request-password-reset` (5/300s), `/reset-password` (10/300s), keyed via `cf-connecting-ip`. Defense-in-depth sliding-window limiter added in `axiara/api/app.py` (`api_auth_rate_limit_per_minute: 30`). | Use shared Redis/PG limiter if scaling FastAPI API horizontally across multiple replicas. |

---

## PHASE 3 — DATABASE & DATA MANAGEMENT

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 3.1 | Review database schema and relationships | PASS | Low | Clean normalized schema in `axiara/db/models.py` (22+ tables) and D1 migrations `0001`–`0008`. | Keep D1 legacy mode explicitly separated from PG authority. |
| 3.2 | Verify primary and foreign keys | PASS | Low | Composite tenant-scoped FKs across `(tenant_id, id)` and `(tenant_id, run_id, claim_id)` added in `0002_hardening.py`. | None required. |
| 3.3 | Add appropriate constraints | PASS | Low | `CHECK` constraints for roles, run states, result statuses, approval states, trust states, origin kinds, task statuses; `UNIQUE` constraints on slugs, idempotency keys, sequences, versions. | None required. |
| 3.4 | Check indexes and query performance | PASS | Low | Partial indexes on `outbox` (unpublished), `tasks` (pending, leased expiry), hot-path indexes on `runs`, `claims`, `evidence`, `checks`, `bridge_nonces`, `egress_quota_events`, `task_queue_index`, `conversations`, `audit_events`. `contracts.py` `list_contract_versions` now uses bounded iterative ancestor/descendant lookups (max 64 up, max 100 versions). | None required. |
| 3.5 | Verify database migrations | PASS | Low | Alembic `0001`–`0006` forward-only additive migrations apply cleanly from empty DB in `pytest` fixture (`tests/conftest.py`). Neon staging confirmed at `0006_production_hardening`. | Restrict production DB role grants to exclude `alembic_version` write access (note `tests/conftest.py:66` grants it only to `axiara_app_test`). |
| 3.6 | Prevent duplicate or invalid records | PASS | Low | Idempotency keys (`uq_runs_tenant_idempotency`), unique slugs, nonce PK, row-locked versioning. `axiara/api/routes/ask.py` wraps `ask-uploads` `Source` creation in `with db.begin_nested():` catching `IntegrityError`. | None required. |
| 3.7 | Validate data before database operations | PASS | Low | Strict Pydantic `StrictModel` (`extra="forbid"`, `strict=True`), SQLGlot validation, strict CSV/JSON quarantine parser, Zod validation in `cloudflare/src/llm.ts`, and strict `ForwardChatRequest`/`ForwardProposalRequest` Pydantic models in `gateway_service.py`. | None required. |
| 3.8 | Implement transaction handling where necessary | PASS | Low | `session_scope()`, short TX worker pattern (`prepare -> compute -> finalize`), `FOR UPDATE` workspace/source/run locks, `db.rollback()` on errors. | None required. |
| 3.9 | Verify database connection handling | PASS | Low | SQLAlchemy `pool_pre_ping=True`, `pool_size=10`, `max_overflow=10`, transaction-local `SET LOCAL statement_timeout='30s'`, `lock_timeout='5s'`, `idle_in_transaction_session_timeout='30s'` (PgBouncer transaction-pooler compatible). | None required. |
| 3.10 | Implement backup and recovery strategy | NEEDS VERIFICATION | High | Documented `pg_dump -Fc` with dedicated `BYPASSRLS` backup role + B2 version snapshot + restore drill in `docs/OPERATIONS_AND_DEPLOYMENT.md:142-151`. Automated scheduled backups on remote Neon/prod infra cannot be verified locally. | Configure automated PITR / scheduled backups and verify restore on remote production DB. |
| 3.11 | Review data retention and deletion | PARTIAL | Medium | `privacy_policies.retention_days` (1–3650) is stored, and `bridge_nonces` / `egress_quota_events` have bounded pruning. Added owner + fresh `auth_time` (`REAUTH_REQUIRED`) + `confirm_slug` (`CONFIRM_SLUG_MISMATCH`) `DELETE /v1/workspaces/{workspace_id}` deleting `Evidence`, `Snapshot`, `Run`, `Artifact` before cascading `Workspace` (tested). No scheduled purge job past `retention_days` and no Better Auth/D1 user account deletion flow yet. | Add scheduled retention enforcement worker, frontend workspace-deletion modal, and Better Auth user deletion flow. |
| 3.12 | Verify Row Level Security | PASS | Low | `ENABLE` + `FORCE ROW LEVEL SECURITY` on all 21 tenant-scoped tables with InitPlan `(SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)`. Worker uses narrow `SECURITY DEFINER` `axiara_active_work_tenants()` without `BYPASSRLS`. Verified in `tests/`. | None required. |
| 3.13 | Check for exposed database credentials | PASS | Low | Only `.env.example` tracked in git. `.env` and `.env.neon.staging` are gitignored with mode `0600`. Zero DB URLs or credentials in frontend or Worker source. | Keep secrets strictly in hosting secret managers. |

---

## PHASE 4 — BACKEND & API

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 4.1 | Validate all incoming requests server-side | PASS | Low | Main FastAPI API uses `StrictModel`. `gateway_service.py` now validates with strict Pydantic `ForwardChatRequest`/`ForwardProposalRequest` (`extra="forbid"`, preserving `403 GATEWAY_CLEARANCE_REQUIRED` on omitted `clearance_token`). `runs.py` enforces strict `Literal` enums on `state`/`result_status`. `ask.py` constructs GHCN SQL via SQLGlot AST nodes. | None required. |
| 4.2 | Standardize API response structures | PASS | Low | Unified error envelope `{reason_code, message, correlation_id, details}` in `axiara/api/app.py`, and structured JSON error responses in `gateway_service.py` and `runner_service.py`. | None required. |
| 4.3 | Use correct HTTP status codes | PASS | Low | Proper 200, 201, 202, 400, 401, 403, 404, 409, 410, 413 (`PAYLOAD_TOO_LARGE` on `app.py`, `gateway_service.py`, `runner_service.py`), 422, 429 (`RATE_LIMITED` + `Retry-After`), 501, 502, 503 usage. | None required. |
| 4.4 | Implement appropriate rate limiting | PASS | Low | `ask.py` passes `rate_key=f"tenant:{ctx.tenant_id}"` to `gateway.forward_chat(...)` (fixing cross-tenant quota sharing). Added bounded sliding-window `_StructuredApiRateLimiter` in `app.py` (240/min API, 30/min auth; exempting `/healthz`, `/readyz`, `/`). | Migrate in-process API limiter to shared Redis/PG if running multiple API replicas. |
| 4.5 | Add pagination to large data responses | PASS | Low | Backward-compatible bounded `limit`/`offset` added to `runs`, `contracts`, `conversations`, `sources`, `snapshots`, `memberships`, `exports`, `privacy/decisions`, and `audit-events` (verified by tests). | None required. |
| 4.6 | Add request timeouts | PASS | Low | `httpx` clients set explicit timeouts; PG uses `statement_timeout='30s'`. `cloudflare/src/python-bridge.ts` now enforces `AbortSignal.timeout` (`300_000ms` SSE, `60_000ms` non-SSE), verified in `python-bridge.test.mjs`. | None required. |
| 4.7 | Handle API failures gracefully | PASS | Low | `gateway.py`, `algebra/worker.py`, and `sql/sandbox.py` guard `resp.json()` against non-JSON proxy HTML error bodies and validate payload shape (tested). | None required. |
| 4.8 | Implement safe retry mechanisms | PASS | Low | `deepseek.py` retries only transient `429`/5xx/timeouts with bounded backoff up to `deepseek_max_retries`. Frontend TanStack Query disables retries on 403/404/501. | None required. |
| 4.9 | Prevent unauthorized API access | PASS | Low | Default-deny auth on all `/v1/*` routes (except public `/v1/meta`, `/healthz`, `/readyz`). `X-Axiara-Assertion` replay-protected in PG `bridge_nonces`. | None required. |
| 4.10 | Validate file uploads | PASS | Low | Backend validates size (`max_ingestion_bytes`), UTF-8, CSV/JSON structure, gzip ratio (50x), row cap (200k). `b2_store.py` enforces streaming `max_read_bytes` (`64 MiB`) checking `ContentLength` + 64 KiB chunks. Frontend validates 2 MB (`/ask`) and 10 MB (`/sources`) before `FileReader.readAsText`. | None required. |
| 4.11 | Prevent mass assignment vulnerabilities | PASS | Low | `StrictModel` with `extra="forbid"` rejects unknown fields across all FastAPI endpoints; explicit field assignment on ORM updates; Zod `z.strictObject` in Worker. | None required. |
| 4.12 | Review API versioning requirements | PASS | Low | All resource routes versioned under `/v1/*`. | Document deprecation policy before `/v2`. |
| 4.13 | Remove unused and unnecessary endpoints | PASS | Low | `/v1/auth/dev-token` disabled in staging/production; `/v1/legacy/*` returns `410`. `health.py` `root()` omits `web_app` and `api_docs` when `settings.is_production` (tested). | None required. |

---

## PHASE 5 — SECURITY AUDIT (OWASP Top 10 Reference)

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 5.1 | HTTPS enforced | PASS | Low | `config.py` and `python-bridge.ts` enforce `https://` in staging/prod; `app.py` emits HSTS in both `staging` and `production`; `frontend/public/_headers` emits global HSTS (`max-age=63072000; includeSubDomains`). Live remote Python origin TLS still verified under 10.7. | Verify remote TLS certificate post-deployment. |
| 5.2 | No API keys or secrets exposed in frontend code | PASS | Low | Zero secret keys in `frontend/`. `NEXT_PUBLIC_AXIARA_AUTH_MODE` (and optional `NEXT_PUBLIC_SITE_URL`) are the only public env flags. | None required. |
| 5.3 | Secrets managed via environment variables / secret manager | PASS | Low | Backend loads via `pydantic-settings` with `SecretStr` for B2 keys; `egress-gateway` isolates `AXIARA_DEEPSEEK_API_KEY`; Worker uses `cf` secret bindings. | Rotate any keys before final production cutover if previously shared locally. |
| 5.4 | SQL injection protection (OWASP A03) | PASS | Low | ORM and `text()` queries are parameterized throughout. `ask.py` GHCN SQL rewritten with SQLGlot AST nodes (`exp.select`, `exp.Literal`, etc.). `bandit -r axiara -ll` reports 0 Medium, 0 High, 0 `#nosec` across 15,284 LOC. | None required. |
| 5.5 | XSS protection (OWASP A03) | PASS | Low | Zero `dangerouslySetInnerHTML`, `innerHTML`, `eval(`, `document.write`. React auto-escaping everywhere; `renderInlineText` emits safe React elements; global CSP added in `frontend/public/_headers` (no `'unsafe-eval'`). | None required. |
| 5.6 | CSRF protection | PASS | Low | State-changing requests in both Cloudflare Worker (`auth.ts:allowedOrigin`) and Pages Functions (`backend/[[path]].ts:18`) verify exact `Origin` match; cookies are `HttpOnly`/`Secure` (`SameSite=Lax`). API bearer/bridge requests do not rely on ambient cookies. | Also reject unexpected preview origins in prod if untrusted previews exist (documented). |
| 5.7 | Correct CORS configuration | PASS | Low | `axiara/api/app.py:55` uses explicit origin allowlist, forbids `*` in staging/production (`config.py:258`). | None required. |
| 5.8 | Secure HTTP headers | PASS | Low | Global `frontend/public/_headers` sets CSP, HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`. `app.py` adds COOP/CORP + HSTS; `gateway_service.py`, `runner_service.py`, `cloudflare/src/*`, `frontend/functions/*`, and `auth-public-proxy.ts` emit `nosniff`, `DENY`, `no-referrer`. CSP verified in headless Chrome (`0` errors). | Note: CSP keeps `'unsafe-inline'` for `script-src`/`style-src` due to Next.js static export constraints; migrate to nonce CSP if moving off static export. |
| 5.9 | Authentication & authorization vulnerabilities checked | PASS | Low | Replay-protected assertions (`bridge_nonces`), row-locked ownership changes, verified `auth_time` reauth, strict RBAC, fail-closed signature verification, `AMBIGUOUS_AUTH_HEADERS` check. `signed_urls.py` now supports keyring rotation with `kid` lookup (wired in `exports.py` & `evidence.py`, tested). | None required. |
| 5.10 | Dependency vulnerability scanning | PARTIAL | High | `frontend`: `postcss <=8.5.22` (1 high, 1 moderate) bundled inside `next@15.5.31` (fix requires breaking upgrade to `next@16.5.3`). `cloudflare`: `glob` (3 moderate) via `@sentry/bundler-plugins` (build-time only). Python: `pip-audit` not installed in `.venv`. | Document advisories clearly (avoid breaking major Next.js upgrade unapproved); add `bandit` to CI; recommend `pip-audit` in CI. |
| 5.11 | File upload security | PASS | Low | Quarantine storage, strict UTF-8/CSV/JSON parsing, zip-bomb cap (50x / 50 MiB), row cap, DuckDB `enable_external_access = false`, `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`. | Add size bounds in `b2_store.py` and frontend file inputs. |
| 5.12 | Input sanitization and validation | PASS | Low | NFKC + zero-width stripping in Shield classifier, strict algebra AST parser (no `eval`/`sympify`), SQLGlot class allowlist, formula-injection escaping in CSV exports (CWE-1236), Markdown escaping, correlation ID regex. | Fix `ask.py` Bandit B608 and `gateway_service.py` schemas. |
| 5.13 | No sensitive information in application logs | PASS | Low | Exception handler logs only type, frame file/line/name, and correlation ID. Audit events use positive metadata allowlist + Shield scan. Sentry sets `dataCollection` flags to `false`. | Maintain safe logging in new structured access log middleware. |
| 5.14 | Debug mode disabled in production | PASS | Low | `docs_url`, `redoc_url`, `openapi_url` are `None` when `is_production`; `enable_dev_auth` forbidden in staging/prod; `v1/meta` hides solver versions in prod; `/readyz` redacts internal fields (`db_role`, `schema_version`, `active_workers`, `auth_mode`, `storage_backend`, `freshest_age_seconds`) in `production`; `config.py` and `gateway_config.py` reject loopback DB URLs in `production` (tested). | None required. |
| 5.15 | No unnecessary public access to internal resources | PASS | Low | Docker Compose isolates `checker` (`checker-internal`, zero internet/DB/B2), `postgres` (`internal`), and `egress-gateway` (`provider-egress` only). `api` binds `127.0.0.1:8000`. | In production hosting, firewall `api` egress to B2 + allowlisted ingestion hosts only. |
| 5.16 | Review SSRF and open redirect risks | PARTIAL | Medium | `axiara/ingestion/ssrf.py` enforces scheme/port/allowlist/blocked-IP checks and re-validates redirects (`follow_redirects=False`). Note residual DNS rebinding window between `validate_egress_url(..., resolve_dns=True)` and `httpx` socket connect (`sources.py:139`). `auth-public-proxy.ts` safely locks redirects to `PUBLIC_ORIGIN`. | Document DNS pinning consideration for ingestion egress; enforce proxy/firewall egress allowlist in prod. |

---

## PHASE 6 — PERFORMANCE OPTIMIZATION

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 6.1 | Optimize frontend bundle size | PASS | Low | Measured via `CF_PAGES_BUILD=1 npm run build`: shared JS 103 kB; `/` 12.9 kB (119 kB FLJS); `/ask` 20 kB (126 kB FLJS); `/runs/view` 7.66 kB (130 kB); `/new` 6.26 kB (122 kB); `/sources` 5.26 kB (127 kB); `/privacy` 4.36 kB (127 kB); `/reset-password` 2.02 kB (108 kB); `/legal/*` 167 B (106 kB); `/login` & `/_not-found` 150 B (103 kB). | None required. |
| 6.2 | Remove unused dependencies and code | PASS | Low | Clean `package.json` (only 6 runtime deps in frontend, 6 in cloudflare) and focused `pyproject.toml`. | None required. |
| 6.3 | Implement code splitting where appropriate | PASS | Low | Next.js App Router automatically splits per-route client bundles; `Suspense` boundaries used on dynamic query pages. | None required. |
| 6.4 | Optimize images, fonts and static assets | PASS | Low | Compact images (27K–137K), self-hosted variable `.woff2` fonts via `next/font/local` with `display: "swap"`. | Add `decoding="async"` on decorative images. |
| 6.5 | Implement suitable caching | PASS | Low | Readiness probes cached; TanStack Query `staleTime: 10_000`; `Cache-Control: no-store` on private APIs, `/login*`, and `/reset-password*`; `Cache-Control: public, max-age=31536000, immutable` configured for `/_next/static/*` in `frontend/public/_headers`. | None required. |
| 6.6 | Optimize database queries | PASS | Low | Hot-path indexes and `InitPlan` RLS in `0002_hardening.py`; batched message stats in `conversations.py`; `contracts.py` `list_contract_versions` replaced full-tenant scan with bounded iterative ancestor/descendant queries. | None required. |
| 6.7 | Avoid unnecessary API requests | PASS | Low | TanStack Query deduplication and `refetchOnWindowFocus: false`. | None required. |
| 6.8 | Check Core Web Vitals | NEEDS VERIFICATION | Low | Not measured with Lighthouse/CrUX on live CDN. | Run Lighthouse against live staging URL post-deployment. |
| 6.9 | Check API response latency | PASS | Low | Structured JSON access logs in `axiara/api/app.py` record `duration_ms`, `method`, `route`, `status_code`, and `correlation_id` without logging bodies/headers/query strings. | Forward logs to external observability platform post-deploy for p95/p99 dashboards. |
| 6.10 | Test under expected concurrent traffic | NEEDS VERIFICATION | Medium | `tests/integration/test_db_pool_limits.py` exists, and concurrency locks are verified. Sustained load testing (k6/Locust) against remote staging has not been executed. | Run k6 load test against staging prior to production promotion. |
| 6.11 | Identify memory leaks | PASS | Low | Added `disposed` guard on `document.fonts?.ready.then(...)` and `ResizeObserver` in `particle-wordmark.tsx`; added streaming `max_read_bytes` cap in `b2_store.py`. Other observers/WebGL contexts already clean up properly. | None required. |
| 6.12 | Optimize third-party integrations | PASS | Low | DeepSeek calls bounded (tokens, retries, 256 KiB cap, timeouts); Sentry traces sampled (`0.1` in prod). | None required. |

---

## PHASE 7 — TESTING & QUALITY ASSURANCE

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 7.1 | Unit tests | PASS | Low | `tests/unit/` (algebra, ask interpreter, b2 store, production components, public chat, repair, shield & reason, sql & ingestion) + `cloudflare/tests/` (43 tests). | Keep adding tests for every fix. |
| 7.2 | Integration tests | PASS | Low | `tests/integration/` (API E2E, ask, conversations, DB pool limits, production workflows, real Better Auth E2E, staging bridge E2E) against real PG17 + FORCE RLS. | Add tests for pagination, rate limits, workspace deletion, request-size cap, structured logging. |
| 7.3 | End-to-end tests | PARTIAL | Medium | Python API E2E + `test_real_better_auth_e2e.py` pass; headless Chrome DOM E2E previously verified (`docs/OPERATIONS_AND_DEPLOYMENT.md`). No automated Playwright test suite committed in repo/CI yet. | Verify static build + live routes in headless Chrome / add smoke verification; recommend committed Playwright suite for CI. |
| 7.4 | Authentication tests | PASS | Low | `cloudflare/tests/auth.test.mjs`, `python-bridge.test.mjs`, `authority-cutover.test.mjs`, `tests/integration/test_real_better_auth_e2e.py`. | None required. |
| 7.5 | Authorization tests | PASS | Low | `tests/security/test_security.py`, `test_audit_regressions.py`, `test_followup_audit_regressions.py`, `test_review_gaps.py`, `test_production_workflows.py` (RLS, RBAC, last-owner, owner transfer, reauth). | None required. |
| 7.6 | API tests | PASS | Low | Full FastAPI route coverage in `tests/integration/` plus 13 new tests in `tests/security/test_production_readiness_fixes.py` (body cap, rate limit, keyring rotation, per-tenant `rate_key`, GHCN AST SQL, pagination, enum filters, `list_contract_versions`, workspace deletion, `gateway_service`/`runner_service`, non-JSON proxy resilience, `b2_store` cap, export `origin_kind`, prod `root()` redaction). | None required. |
| 7.7 | Database operation tests | PASS | Low | Real PG17 migrations, composite FKs, RLS isolation, pool limits, advisory locks, lease recovery. | None required. |
| 7.8 | Form validation tests | PARTIAL | Low | Server-side strict schema tests exist; no committed frontend unit/component tests (Vitest/RTL) for forms. | Add frontend smoke verification and document unit-test gap. |
| 7.9 | Error handling tests | PASS | Low | Tested across `tests/security/`, `tests/reliability/`, `cloudflare/tests/`, and `test_production_readiness_fixes.py` (413 payload-too-large, 429 rate limit, non-JSON gateway/runner errors, and built Next.js `404.html`/error boundaries). | None required. |
| 7.10 | Mobile responsiveness tests | NEEDS VERIFICATION | Low | Previously manually/Chrome verified; no automated viewport test in CI. | Verify layout rules and document automated viewport testing recommendation. |
| 7.11 | Regression tests | PASS | Low | Dedicated `test_audit_regressions.py`, `test_followup_audit_regressions.py`, `test_review_gaps.py`, plus Hypothesis property tests (`tests/property/`). | Add regressions for every bug fixed in this pass. |
| 7.12 | Critical user journey tests | PASS | Low | Full Ask -> Run -> Evidence -> Export -> Reload -> Revoke tested in `test_staging_bridge_e2e.py` and `test_real_better_auth_e2e.py`. | None required. |
| 7.13 | Load testing | NEEDS VERIFICATION | Medium | Not run against remote staging/production capacity. | Run k6/Locust before production promotion. |
| 7.14 | Security testing | PARTIAL | Low | `bandit -r axiara -ll` (0 Medium/High) and frontend `npm run lint` added to `.github/workflows/ci.yml`; pytest security suite + `npm audit` run locally. `pip-audit` is not yet installed in `.venv` or CI. | Install and run `pip-audit` in CI alongside `bandit`. |

---

## PHASE 8 — ERROR HANDLING & RELIABILITY

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 8.1 | Global frontend error handling | PASS | Low | Added `frontend/src/app/error.tsx` and `frontend/src/app/global-error.tsx` (built cleanly). | None required. |
| 8.2 | Backend exception handling | PASS | Low | `axiara/api/app.py` and `axiara/reason/gateway_service.py` catch `AxiaraError`, `RequestValidationError`, and unhandled `Exception` without leaking stack traces. | None required. |
| 8.3 | Meaningful user-facing error messages | PASS | Low | Stable `reason_code` + clear messages mapped cleanly on frontend. | None required. |
| 8.4 | No internal stack traces exposed to users | PASS | Low | Verified in `app.py`, `gateway_service.py`, `runner_service.py`, and `cloudflare/src/index.ts`. | None required. |
| 8.5 | Database connection failure handling | PASS | Low | `bridge_nonces` and `egress_quota_events` fail closed with HTTP 503; `readyz` catches keyring parse errors and reports `503` instead of `500`; `pool_pre_ping=True`. | None required. |
| 8.6 | Third-party API failure handling | PASS | Low | DeepSeek/B2/checker failures fail closed cleanly; `gateway.py`, `algebra/worker.py`, and `sql/sandbox.py` guard `resp.json()` against non-JSON proxy HTML error bodies (tested). | None required. |
| 8.7 | Graceful degradation | PASS | Low | Falls back to local-only mode when DeepSeek is unconfigured; WebGL falls back to CSS fade; checker timeout returns honest `UNKNOWN`. | None required. |
| 8.8 | Retry and timeout strategies | PASS | Low | Explicit retries/timeouts in Python & DeepSeek; `cloudflare/src/python-bridge.ts` enforces `AbortSignal.timeout` (`300_000ms` SSE, `60_000ms` non-SSE), tested. | None required. |
| 8.9 | Health check endpoint | PASS | Low | `/healthz` and `/readyz` + Worker `/health` and `/ready`. `/readyz` redacts `db_role`, `schema_version`, `active_workers`, `auth_mode`, `storage_backend`, `freshest_age_seconds` in `production` (retains full detail in dev/test/staging). | None required. |
| 8.10 | Recovery procedures | PASS | Low | Lease expiry + fencing tokens + SIGKILL recovery + outbox relay + replay runner (`axiara.trace.replay`) documented and tested. | None required. |
| 8.11 | Rollback strategy | PASS | Low | Documented additive forward migrations and coherent-authority rollback procedure in `docs/OPERATIONS_AND_DEPLOYMENT.md:106-123`. | None required. |

---

## PHASE 9 — MONITORING & OBSERVABILITY

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 9.1 | Application error monitoring | PARTIAL | Medium | Cloudflare Worker integrates `@sentry/cloudflare` (`cloudflare/src/instrument.server.ts`) with strict privacy settings. Python API/worker and Next.js frontend have no Sentry / OpenTelemetry exporter wiring yet. | Document DSN/OTel hookup; keep privacy-safe error capture ready without adding heavy unapproved SaaS deps. |
| 9.2 | Structured backend logging | PASS | Low | Added privacy-safe structured JSON access & unhandled-exception logging in `axiara/api/app.py` (logs `method`, `route`, `status_code`, `duration_ms`, `correlation_id`; zero query strings/bodies/headers/tokens, tested). | Ship JSON stdout logs to centralized collector post-deploy. |
| 9.3 | API latency monitoring | PARTIAL | Low | Per-obligation `duration_ms` on checks plus HTTP `duration_ms` emitted in structured JSON access logs. External latency dashboards/SLOs require hosting setup. | Configure p95/p99 latency charts & alerts post-deployment. |
| 9.4 | Database monitoring | PARTIAL | Medium | `axiara_queue_health()` and `axiara_worker_health()` exposed via `/readyz`. Remote PG metrics/slow-query dashboards need hosting setup. | Configure Neon/Postgres alerts post-deployment. |
| 9.5 | Uptime monitoring | NEEDS VERIFICATION | Medium | Endpoints `/healthz`, `/readyz`, `/health`, `/ready` exist; external uptime monitor (e.g., Better Stack) not configured locally. | Configure external uptime checks + synthetic checks post-deployment. |
| 9.6 | Critical failure alerts | NEEDS VERIFICATION | Medium | No alert routing rules visible in repo; requires Sentry/Better Stack/hosting setup. | Configure alerts for 5xx spike, `/readyz` 503, worker heartbeat loss, queue age >300s. |
| 9.7 | Request and correlation IDs | PASS | Low | `_sanitize_correlation_id` validates/generates `X-Correlation-Id` on every request, attaches to responses, error bodies, and audit logs; Worker forwards it. | Propagate `correlation_id` into structured log records. |
| 9.8 | Audit logs for sensitive actions | PASS | Low | `audit_events` + `privacy_decisions` with positive metadata allowlist and payload-free records. | None required. |
| 9.9 | Monitoring for resource usage | NEEDS VERIFICATION | Medium | Docker limits (`mem_limit`, `cpus`, `pids_limit`) set in `docker-compose.yml`; remote container metrics dashboards require hosting setup. | Configure container CPU/memory/OOM alerts on remote host. |
| 9.10 | Production debugging strategy | PASS | Low | Deterministic replay runner (`axiara.trace.replay`), correlation IDs, redacted audit trail, safe exception locations. | Enhanced further by structured JSON access logs. |

---

## PHASE 10 — DEPLOYMENT & DEVOPS

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 10.1 | Separate development and production environments | PASS | Low | `AXIARA_ENV` (`development`/`test`/`staging`/`production`), `SENTRY_ENVIRONMENT`, separate `axiara_migrator` vs `axiara_app` DB roles, `.env.neon.staging` isolated from prod. | None required. |
| 10.2 | Correct production environment variables | NEEDS VERIFICATION | High | Live Cloudflare Worker `axiara-api` does not yet have `AUTHORITY_MODE=python`, `PYTHON_API_ORIGIN`, or `BRIDGE_*` configured (per `docs/OPERATIONS_AND_DEPLOYMENT.md`). | Provision remote Python containers + configure all required secrets in secret managers after approval. |
| 10.3 | CI/CD pipeline | PARTIAL | Low | `.github/workflows/ci.yml` runs Python `ruff`, `mypy`, `bandit -r axiara -ll`, `pytest` (PG17), Cloudflare `typecheck`/`test`, and frontend `typecheck`/`lint`/`build`. No automated CD deploy gating pipeline in repo. | Keep CI required branch check enabled; add `pip-audit` and CD promotion step when hosting is selected. |
| 10.4 | Automated tests before deployment | PARTIAL | Medium | CI runs tests on push/PR; no automated CD deploy gating pipeline in repo. | Keep CI required branch check enabled on GitHub. |
| 10.5 | Build verification | PASS | Low | Verified `ruff`, `mypy`, `bandit` (0 Medium/High), `pytest -q` (`227 passed, 1 warning`), Cloudflare `typecheck`/`test` (`43 pass`), frontend `typecheck`/`lint`/`CF_PAGES_BUILD=1 npm run build`, and headless Chrome smoke + CSP checks. | None required. |
| 10.6 | Domain and DNS configuration | NEEDS VERIFICATION | Medium | Currently on `*.pages.dev` and `*.workers.dev` (no custom DNS zone configured per `cloudflare/README.md`). | Configure custom domain + DNS + update `PUBLIC_ORIGIN`/CORS/OAuth callback URLs if desired. |
| 10.7 | SSL certificate verification | NEEDS VERIFICATION | Medium | Managed TLS on Cloudflare Pages/Workers; remote Python API origin TLS requires verification upon hosting setup. | Verify HTTPS certificate & HSTS after deploying Python containers. |
| 10.8 | Production database configuration | NEEDS VERIFICATION | High | Neon PG17 staging (`rapid-heart-56362238`) is live at `0006_production_hardening`; production cutover + D1 reconciliation await approval. `config.py` and `gateway_config.py` now reject loopback DB URLs (`localhost`, `127.0.0.1`, `[::1]`) in `production` (tested). | Complete remote production cutover & D1->PG reconciliation after approval. |
| 10.9 | Deployment verification | NEEDS VERIFICATION | High | Local 4-container Compose + Chrome E2E verified; remote live single-authority deployment not yet performed. | Verify `/healthz`, `/readyz`, `/health`, `/ready`, and E2E journey after remote deploy. |
| 10.10 | Rollback procedure | PASS | Low | Documented in `docs/OPERATIONS_AND_DEPLOYMENT.md:106-123`. | None required. |
| 10.11 | Database migration deployment strategy | PASS | Low | Immutable forward-only additive migrations + separate `AXIARA_MIGRATION_DATABASE_URL` + dry-run `scripts/reconcile_d1_to_pg.py`. | None required. |
| 10.12 | No development credentials in production | PASS | Low | `enforce_production_invariants()` rejects `dev-only`, `replace-with-`, weak (<32 byte) secrets, and `enable_dev_auth` in staging/production. | Also reject `127.0.0.1` in production DB URLs. |
| 10.13 | Verify hosting resource limits | PARTIAL | Low | `checker` in `docker-compose.yml` has `pids_limit: 64`, `mem_limit: 768m`, `cpus: 1.0`. `api`, `worker`, `egress-gateway` lack explicit memory/CPU/PID caps in Compose. | Document/add resource limits on remote orchestrator and optional Compose limits. |

---

## PHASE 11 — SEO & WEB STANDARDS

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 11.1 | Unique page titles | PASS | Low | Root `layout.tsx` sets `title.template: "%s | Axiara"`; route `layout.tsx` files set unique titles and `robots: { index: false, follow: false }` for private/auth routes (`ask`, `login`, `privacy`, `sources`, `new`, `runs/view`, `reset-password`). | None required. |
| 11.2 | Meta descriptions | PASS | Low | Tailored descriptions on `/`, `/legal/privacy`, and `/legal/terms`. | None required. |
| 11.3 | Sitemap.xml | PASS | Low | Static `frontend/src/app/sitemap.ts` (`force-static`) outputs `out/sitemap.xml` listing `/`, `/legal/privacy`, and `/legal/terms`. | None required. |
| 11.4 | Robots.txt | PASS | Low | Static `frontend/src/app/robots.ts` (`force-static`) outputs `out/robots.txt` allowing `/` and `/legal/`, disallowing `/ask`, `/runs`, `/sources`, `/new`, `/privacy`, `/login`, `/reset-password`, `/api/`. | None required. |
| 11.5 | Canonical URLs | PASS | Low | `metadataBase` set in `layout.tsx` (overridable via `NEXT_PUBLIC_SITE_URL`); `alternates.canonical` set explicitly on `/`, `/legal/privacy`, and `/legal/terms` only (not inherited by private/`404` pages). | None required. |
| 11.6 | Open Graph metadata | PASS | Low | `openGraph` and `twitter` card metadata configured in `layout.tsx`. | None required. |
| 11.7 | Favicon | PASS | Low | `frontend/src/app/icon.png` (27K) present and served automatically by Next.js App Router. | None required. |
| 11.8 | Proper semantic HTML | PASS | Low | Landmarks (`<header>`, `<main>`, `<section>`, `<footer>`, `<nav>`, `<dl>`, `<dialog>`), duplicate `id="how-it-works"` removed (verified count `1` on `/`), `aria-expanded` added on `Disclosure`. | None required. |
| 11.9 | Structured data where applicable | PASS | Low | Static `SoftwareApplication` JSON-LD `<script type="application/ld+json">` added to `/` (`page.tsx`). | None required. |
| 11.10 | Search engine indexing verification | NEEDS VERIFICATION | Low | Requires Google Search Console / Bing Webmaster verification on live domain. | Submit `sitemap.xml` once live custom/canonical domain is finalized. |

---

## PHASE 12 — LEGAL & PRIVACY

| # | Checkpoint | Status | Risk | Evidence | Recommended Fix |
|---|---|---|---|---|---|
| 12.1 | Privacy policy | PARTIAL | Medium | Public `frontend/src/app/legal/privacy/page.tsx` created and built (`canonical`, `index, follow`), covering data collected, retention, storage, subprocessors, rights, and cookie disclosure. Contains explicit operator placeholders for legal entity/contact inbox and requires counsel/DPA review before launch. | Populate operator identity, contact email, and complete legal/DPA review. |
| 12.2 | Terms and conditions | PARTIAL | Medium | Public `frontend/src/app/legal/terms/page.tsx` created and built (`canonical`, `index, follow`), covering acceptable use, verification scope limitations, and liability disclaimer. Requires operator details & legal review. | Populate operator legal entity, governing law, and review with counsel. |
| 12.3 | Cookie consent where legally required | PASS | Low | Only strictly necessary `HttpOnly`/`Secure` auth session cookie is set (zero analytics/ad/tracking cookies), disclosed on `/legal/privacy`. | Add opt-in consent banner only if non-essential analytics/tracking cookies are introduced later. |
| 12.4 | Data protection compliance | PARTIAL | Medium | Strong technical safeguards (RLS, Shield default-deny, Sentry `dataCollection: false`, encryption in transit, redacted logs) + public `/legal/privacy`. DPAs (DeepSeek, Cloudflare, Backblaze, Neon) and operator DPO/contact details require review. | Complete DPA execution & legal-counsel review before commercial launch. |
| 12.5 | User data deletion functionality | PARTIAL | Medium | Added owner + fresh `auth_time` (`REAUTH_REQUIRED`) + `confirm_slug` (`CONFIRM_SLUG_MISMATCH`) `DELETE /v1/workspaces/{workspace_id}` in Python API (handles FK `ON DELETE RESTRICT` cascade safely, tested). Frontend workspace-deletion modal, Better Auth/D1 user account deletion flow, and scheduled object-store blob purge past `retention_days` still pending. | Build workspace-deletion UI modal + Better Auth account deletion flow + retention purge worker. |
| 12.6 | Third-party integration disclosures | PASS | Low | DeepSeek, Google OAuth, Cloudflare Workers/D1/Pages, Backblaze B2, Neon PostgreSQL, Better Auth Infrastructure, and Sentry are disclosed on `/legal/privacy`. | Keep updated as subprocessors change. |
| 12.7 | Contact and support information | PARTIAL | Medium | Support/privacy contact section added on `/legal/privacy` and `/legal/terms`, currently marked with operator placeholder awaiting a real monitored inbox before launch. | Replace placeholder with verified support/privacy email address. |
| 12.8 | Data collection transparency | PASS | Low | `/legal/privacy` and `/legal/terms` linked from `/` and `AuthGate` footer so visitors can inspect data practices before sign-in. | None required. |

---

## Prioritized Fix Plan (Execution Status)

All local code-level fixes across categories 1–5 below have been implemented and verified (0 remaining `FAIL` items out of 146 checkpoints: 111 `PASS`, 21 `PARTIAL`, 14 `NEEDS VERIFICATION`). Remaining non-`PASS` items are remote hosting/cutover verification, live OAuth/email/backup drills, operator legal/DPA sign-off, breaking dependency advisories, and future roadmap enhancements tracked in [PRODUCTION_READINESS_FINAL_REPORT.md](file:///Users/chipichipi/Documents/Axiara/PRODUCTION_READINESS_FINAL_REPORT.md).

1. **Critical / High Security & Auth (Done):**
   - Per-tenant `rate_key` isolation on `gateway.forward_chat` in `axiara/api/routes/ask.py`.
   - Global security headers added to `frontend/public/_headers`, `frontend/functions/**`, `cloudflare/src/*`, `gateway_service.py`, `runner_service.py`.
   - FastAPI global request body size limit (`413`), HSTS in staging, loopback (`localhost`/`127.0.0.1`/`[::1]`) production DB URL guard, and bounded sliding-window API rate limiter.
   - `ask.py` GHCN SQL construction refactored to SQLGlot AST builders (0 Bandit B608 warnings, 0 `#nosec`).
   - Strict Pydantic schemas added to `gateway_service.py` (preserving `403 GATEWAY_CLEARANCE_REQUIRED` when `clearance_token` is omitted) and keyring `kid` rotation support added to `signed_urls.py` (`exports.py` & `evidence.py`).
   - `AuthGate.tsx` `/privacy` bypass bug fixed (signed-out visitors see workspace sign-in, not dev-token UI).
2. **Data Integrity, Reliability & Error Handling (Done; `WorkspaceSettings.llm_model` in `ask.py` deferred):**
   - Concurrent `ask-uploads` `IntegrityError` savepoint handling added in `ask.py` (`WorkspaceSettings.llm_model` remains validated/stored in `settings.py` and not yet applied in Python `ask.py`).
   - `contracts.py` `list_contract_versions` full-table scan replaced with bounded iterative ancestor/descendant lookup.
   - Backward-compatible pagination (`limit`, `offset`) added across list endpoints and `Literal` enum validation added on `list_runs` filters.
   - `exports.py` now inherits SQL snapshot `origin_kind` instead of hardcoding `production`.
   - Guarded `resp.json()` on remote proxy errors (`gateway.py`, `algebra/worker.py`, `sql/sandbox.py`), added `AbortSignal.timeout` in `python-bridge.ts`, added streaming byte cap in `b2_store.py`, hardened `health.py` (`root()` & `readyz()` keyring errors & prod redaction).
   - Added reauth-guarded owner `DELETE /v1/workspaces/{workspace_id}` endpoint with FK-safe cascade delete (frontend UI modal + retention purge worker + Better Auth user deletion deferred).
3. **Observability & CI (Done):**
   - Structured JSON logging formatter + request latency/correlation ID access log middleware added in `axiara/api/app.py` (never logging secrets/bodies/headers/query strings).
   - `bandit -r axiara -ll` and frontend `npm run lint` added to `.github/workflows/ci.yml`.
4. **Frontend Error Pages, UX, A11y, Performance, SEO & Legal (Done):**
   - Added `not-found.tsx`, `error.tsx`, `global-error.tsx`.
   - Fixed `WorkspaceDrawer.tsx` double `Escape` listener bug, `ask/page.tsx` `Disclosure` `aria-expanded`, clipboard `try/catch`, file-size limits, `Authorization: Bearer better-auth` header cleanup, `window.alert()` replacement in `session.tsx`, `particle-wordmark.tsx` unmount guard, `page.tsx` duplicate `id="how-it-works"`, neutral admin copy in `privacy/page.tsx`.
   - Added public `/legal/privacy` and `/legal/terms` pages (linked from `/` and `AuthGate` footer; operator placeholders flagged for launch).
   - Added SEO metadata (`metadataBase`, `title.template`, `openGraph`, `twitter`, per-page `canonical`, per-route titles/`noindex`), static `sitemap.ts`, `robots.ts`, and `SoftwareApplication` JSON-LD on `/`.
   - Fixed `README.md` dead route links & outdated test count.
5. **Regression & Security Tests + Full Verification (Done / final pytest finishing):**
   - Added `tests/security/test_production_readiness_fixes.py` (13 tests) and updated `cloudflare/tests/python-bridge.test.mjs`.
   - Verified `ruff`, `mypy`, `bandit`, `pytest -q` (`227 passed, 1 warning in 146.29s`), Cloudflare `typecheck`/`test` (`43 pass, 0 fail`), frontend `typecheck`/`lint`/`CF_PAGES_BUILD=1 npm run build`, and headless Chrome smoke + CSP checks.
