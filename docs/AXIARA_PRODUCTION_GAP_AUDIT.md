# Axiara production completion — independent follow-up audit

## Verdict
The attached report establishes useful local progress, not production completion. The live Worker /health returned {"status":"ok","migration":"incomplete"} during this review. Local tests are not a deployment or security certification. No live data was changed. Findings below are source-review findings unless noted; reproduce in staging before sign-off.

## P0 — one authority, including identity and user journeys

1. **Split authority.** cloudflare/src/index.ts:76-109 still lists/creates workspaces and memberships in D1; bridged Python checks PostgreSQL memberships. python-bridge.ts:18-28 excludes /v1/ask, /v1/conversations, /v1/privacy/policy and /v1/privacy/decisions. index.ts:126 continues edge ask. Thus an Ask run can be written in D1 while /v1/runs/{id} reads PostgreSQL; a newly created workspace exists only in D1. A PG revocation can leave edge access alive. The docs explicitly call Ask D1/local, contradicting the single-authority completion claim.
   **Fix:** Choose an explicit authority mode. In Python mode route workspace create/list, membership, ask, conversations, policy, runs, exports and source operations to Python or a consciously separated identity-only service that consults the same authorization source. Preserve UI schemas or adapt them. Migrate IDs, memberships, policies, conversations, runs and artifacts with reconciliation; otherwise label old history read-only with distinct IDs. Create workspaces transactionally in the authoritative DB. Never trust D1 membership for protected data in this mode. Reject incomplete bridge configuration with 503 rather than silently falling back. Partition legacy routes explicitly.
   **Test:** create workspace -> ask -> open returned run -> inspect evidence -> export -> reload conversation; revoke membership -> every endpoint and stream denies immediately. Test new and migrated workspaces and rollback without split writes.

2. **Nonce replay window.** axiara/auth/service_assertion.py accepts exp up to 5 seconds in the past but record_nonce_db deletes nonces at expires_at < now. A captured assertion can be accepted again during that skew window. The in-memory cache has the same expiry mismatch and evicts live entries when full.
   **Fix:** retain nonce until exp + allowed skew (plus a conservative clock margin); cleanup asynchronously in bounded batches. Atomic insert with unique jti, shared durable store, fail closed if unavailable; remove production fallback. Consider binding assertion to HTTP method, path/query, workspace and body digest where feasible. Test replay after exp within skew, concurrent replicas and DB failure. Use TLS and never log tokens.

3. **Authorization/ownership races.** axiara/api/routes/auth.py upsert can downgrade an existing owner to a non-owner without the last-owner guard in delete. Concurrent owner deletions can both count the other owner. MembershipCreateRequest excludes owner, so there is no owner transfer path. Worker polls only configured AXIARA_WORKER_TENANT_IDS (worker_main.py), so newly created workspaces can queue forever.
   **Fix:** serialize all membership mutations using a workspace row lock, check last owner on update and delete, introduce explicit owner transfer with reauthentication/audit. Implement secure active-tenant discovery or controlled scheduler registration; test new tenant jobs and simultaneous owner changes. Avoid an unrestricted bypass-RLS app role.

4. **Sandbox and egress are not deployed controls.** algebra/worker.py and sql/sandbox.py use subprocess resource limits; this is not network/filesystem isolation. reason/gateway.py limiter is process-local; a class named gateway is not a separate network boundary.
   **Fix:** deploy disposable restricted checker containers or equivalent isolation with no network, no secrets, read-only root and only staged input; enforce CPU/memory/time limits and kill process tree. Keep DB/B2 access in supervisor, provider calls in separate authenticated egress service. Shared atomic quota store with fail-closed behavior. Verify denied network and filesystem access from actual deployed checker.

## P1 — correctness and operational evidence

5. **Evidence acceptance can fail open for signatures.** trace/evidence.py checks a signature only if present, and skips verification of a present signature if neither keyring nor secret is supplied. It does not enforce required signing when keyring is supplied. Accepting an absent signature in signed mode undermines the signing claim.
   **Fix:** explicit require_signature policy, reject absent signature/key ID, unknown keys and invalid signatures; reject unexpected signed artifacts without verifier; bind signed payload to tenant/run/claim/scope/contract/input/checker. Test tampering, missing signature, wrong scope, wrong key and key rotation. Keep historical unsigned evidence labeled.

6. **Readiness is shallow.** api/routes/health.py reports b2_configured based on bucket presence and queue ok based on table existence; no proof of functioning storage, active workers, schema head or sandbox. A /v1/runs GET is not a replay.
   **Fix:** compare required migration revision, verify DB permissions, heartbeat/oldest queued age, use bounded separate B2 write/read/hash/delete probes and isolated canary jobs. Separate liveness from readiness; avoid costly probes per request. Include a real replay runner using pinned input artifacts, checker versions and configuration, not just a curl to retrieve a run.

7. **Approval and plan semantics need proof.** orchestrator.py accepts draft contracts (only needs_review and rejected are blocked), while the brief promises approved contracts. planner.py produces a DAG, but compute_run_verification dispatches directly to an adapter; stored plan steps are not proof each step was executed. critic_report is recorded, but finalize_run_execution passes alg_report.status / sql_report.status straight to validation without gating on critic_report.complete.
   **Fix:** define which drafts are explicitly user-approved, enforce approved/valid version at execution and commit; record actual step results and budgets or call the plan descriptive. Gate PROVED_SCOPED/TESTED_SNAPSHOT on required obligations, and reject/inconclusively label missing checks. Test disabled critic and forged/missing obligation results.

8. **Migration/release safety.** git status shows 0001_initial_schema.py modified and many new files untracked. The observed 0001 diff is only a lint comment, not a schema change; preserve shipped migrations nonetheless. Docs recommend downgrade that drops columns/nonces. Local files may not be included in a release.
   **Fix:** restore released migrations to shipped content and put changes in new forward migrations. Test fresh and production-like prior-version upgrade, backup restore and rollback compatibility. Stage reviewed files including new code, lockfiles and migrations; exclude secrets/build state. Prefer rolling back app code while keeping compatible additive schema; never delete live evidence as rollback.

9. **Cutover configuration.** config.py requires OIDC JWKS in staging/production even for a bridge-only deployment; readiness does not verify bridge enabled or active key matching. Bridge forwards only selected headers; cross-language tests test minting, not actual full browser/API flow.
   **Fix:** make auth mode explicit and validate all required secrets and key IDs at startup; disable unused bearer auth. Test real session -> bridge -> PG membership -> action and logout/revocation with a real staging stack. Restrict origin access, rate-limit and test invalid/expired assertions.

10. **Resource and source lifecycle.** Explicit tenant worker list is not scalable, API and checker resource budgets need real enforcement, and source approval/real NOAA provenance and B2 restoration require real staging evidence.
    **Fix:** add controlled tenant scheduling and backpressure; use real pinned approved source, verify observation units/flags and independent results; test missing object, source rejection while run active, invalidation and restore. Recheck dependencies at commit to prevent stale proofs.

## Release sequence
1. Resolve P0 routing/identity, nonce retention, ownership and scheduling with integration tests.
2. Provision isolated staging (API, supervisor, sandbox, egress gateway, PostgreSQL, B2, Worker). Configure secrets through secret manager, never commit values.
3. Run migration rehearsal and reconciliation on a copy; preserve a rollback snapshot and use a read-only cutover window or controlled change capture.
4. Run full test suite on isolated test DB; exercise real browser workflows and failure drills, including worker kill, B2 outage, stale lease, expired token, cross-tenant attempts and restore.
5. Verify signed evidence independently; run representative supported and unsupported algebra/SQL benchmark cases. Report false acceptances and abstentions, not just passing test counts.
6. Canary cutover with explicit authority flag, observe errors/queue/egress, then promote. Rollback must route to a coherent authority and reconcile writes, not merely unset PYTHON_API_ORIGIN.

## Prompt for Antigravity
Read this audit and the original implementation brief. Fix P0 first, then P1 in small tested changes. Reproduce each finding with a failing regression test before fixing it. Preserve existing user changes. Demonstrate end-to-end routing against a staging-like stack, including revoked access and new workspaces. Report exact commands, results, remaining blockers and deployment evidence. Do not deploy or mutate production without explicit approval. Do not mark the project complete from local unit tests alone.
