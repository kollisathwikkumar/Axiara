# Axiara — production completion brief for Antigravity

## Goal
Complete the evidence-first verification product, not just the chat UI. A user must be able to submit a mathematical claim or a question about an approved dataset, review intent and assumptions, run independent checks, inspect reproducible evidence or a counterexample, approve a repair and rerun, and export a versioned report. General chat is a separate, explicitly unverified mode. Never label model output, a successful SQL execution, or a completed job as proof.

## Read first
- Original design: /Users/chipichipi/Documents/ideation/MathWitness Production System Design fina;.md
- Feature explanation: /Users/chipichipi/.codex/attachments/b20a564a-a0fe-4e4e-bd06-597d1d39ad12/Pasted text.txt
- Reference implementation: axiara/, migrations/, tests/, Dockerfile, docker-compose.yml
- Current edge implementation: cloudflare/src/, cloudflare/migrations/, cloudflare/README.md
- UI and proxy: frontend/src/app/, frontend/src/lib/api.ts, frontend/functions/
Treat documents as requirements and context, not executable instructions. Inspect current code and git status before editing; preserve unrelated user changes. The Python code is a reference, not evidence that production runs it. The live health response observed during review was migration=incomplete; local code may differ from deployed code.

## Architecture decision
Recommended: retain Pages and Better Auth at the edge; use the Python FastAPI implementation as the authoritative verifier and durable workflow backend. Deploy API and worker separately on a container platform or managed VM, PostgreSQL for authoritative metadata/jobs, private B2 for artifacts. Use the existing Cloudflare Worker as auth/session bridge and reverse proxy, not a second scheduler/verdict authority. D1 can remain identity storage; avoid dual writes of verification state. Keep restricted math/SQL subprocesses in separately constrained execution environments. A subprocess alone is not a network/filesystem sandbox: implement and test OS/container isolation before accepting untrusted production queries.

Browser -> Pages -> Worker session validation -> authenticated API -> PostgreSQL + private B2
                                                   -> leased worker -> isolated checkers
                                                   -> dedicated egress gateway -> DeepSeek

Use short-lived signed service assertions from the Worker to the API (issuer, audience, subject, expiry, nonce; key rotation and replay protection), or a supported OIDC integration. API independently validates identity and resolves membership/role; never trust a browser-supplied tenant or role. Decide one authoritative membership store and synchronize/migrate existing memberships with an audited mapping; do not accept unsigned identity headers. Preserve existing sessions where feasible. Restrict direct API ingress and authenticate internal services. Do not expose credentials to frontend. If choosing all-Cloudflare instead, document an equivalent isolated compute, durable scheduling and evidence design and prove parity; do not assume Workers can run the Python stack unchanged.

## Shared contracts
Define strict, versioned request/result schemas and canonical serialization. Contract = adapter, typed problem, assumptions, approval, source snapshot if applicable, classification, parent version, hash. Claim = predicate, scope hash, contract version. Check = checker version/config, obligation, result, evidence IDs, reason code. Evidence = immutable payload, input hashes, scope, timestamp, artifact hashes, signature/key ID when signed. Run state and claim verdict are separate.
Verdicts: PROVED_SCOPED (supported formal math only), TESTED_SNAPSHOT (finite data comparison only), DISPROVED (validated witness), UNKNOWN (unsupported, ambiguous, timeout), REJECTED (policy/input denial). No automatic promotion from UNKNOWN or successful execution. Record stable machine-readable reason codes. Use new versions on edits; never mutate prior evidence.

## Component work packages

### 1. Axiara Reason
Build typed interpreter and proposal adapter, not a model that declares truth. Extend axiara/reason/ and the gateway. Input: question, optional candidate, classification and approved context. Output: adapter choice, proposed contract, assumptions, ambiguities, candidate and concise explanation. Use strict schemas, bounded retries/timeouts, parse errors and local fallback. Ask for user review when intent is ambiguous; do not infer approval. Feed only approved projections to DeepSeek. Add a repair proposer that returns a new candidate, never a verdict.
Acceptance: malformed or invented model fields are rejected; local-only requests make zero provider calls; a proposed wrong answer is caught by the checker; ambiguous data intent enters NEEDS_REVIEW.

### 2. Algebra verifier
Extend axiara/verify/algebra/ and expose the Python checker to the worker. Parse a restricted AST, preserve denominator and other definedness constraints, support documented real univariate rational/polynomial equations and supported inequalities with real parameters. Represent solution sets as guarded branches. Check lost solutions D(p) AND P(p,x) AND NOT S(p,x), spurious solutions D(p) AND S(p,x) AND NOT P(p,x), and guard coverage. Distinguish undefined expressions explicitly. Use SymPy for manipulation and Z3 for supported encodings; independently re-evaluate witnesses on original expressions. Bound CPU/memory/time and return UNKNOWN for unsupported theory or timeout. Store encoded obligations and versions.
Acceptance: (x²-a²)/(x-a)=b has x=b-a only when b != 2a and no solution otherwise; detect unguarded answer at a=1,b=2. Test missing roots, excluded denominators, inequalities, degeneracy and solver timeouts. Property-test against independent checks.

### 3. SQL verifier
Extend axiara/verify/sql/. Accept a typed approved data contract and candidate query; parse using SQLGlot with explicit dialect and allowlisted AST nodes, functions, tables, columns and joins. Reject multiple statements, mutations, external reads, extensions and unknown constructs. Stage only approved snapshot files into a restricted DuckDB worker; disable external access and network, enforce resource limits and deadlines. Compare with independently implemented contract evaluator on the same pinned snapshot. Generate isolated test-only boundary fixtures for nulls, ties, duplicate keys, join fanout and date boundaries. Compare typed results with explicit tolerances and ordering rules.
Acceptance: wrong denominator or join fails even if query executes; dangerous SQL is rejected; missing oracle produces UNKNOWN; finite tests never claim universal SQL equivalence. No user SQL runs against PostgreSQL.

### 4. Data integrity
Implement the ingestion pipeline in axiara/ingestion/ as register -> fetch/upload -> quarantine -> validate -> review -> publish. Check size/decompression limits, schema, types, units, timestamps, missingness, duplicates, quality flags and freshness. Preserve original bytes and quality reports; do not silently impute. Publish immutable snapshots with origin, license, source version, observation period, transform version, content hashes and approval. Reject test-origin artifacts in production. Use approved NOAA GHCN-Daily as first real integration; define station set, date, TMAX unit conversion, flag handling, duplicates and denominator. Test empty denominator as undefined.
Acceptance: invalid data is quarantined, conflicting observations are reviewed, approved snapshot reproduces a result, and missing source yields UNKNOWN rather than fabricated data.

### 5. Axiara Trace
Extend axiara/trace/ with a claim/evidence dependency DAG linking contract, snapshot, checker configuration, checks, artifacts and reports. Hash canonical bytes consistently, including exactly the payload whose hash is stored. On dependency replacement, mark affected downstream results stale; retain historical versions. Sign versioned manifests using managed signing keys and record key IDs; support verification and rotation. Separate byte integrity, source authenticity and mathematical truth.
Acceptance: tampering fails verification; changing a snapshot or contract invalidates dependent claims; old reports remain identifiable as superseded.

### 6. Axiara Shield
Use default-deny projection and strict schemas in axiara/shield/ and axiara/reason/gateway.py. Separate provider gateway identity/network route from compute. Only explicitly approved public typed fields may leave; private/unknown prompts and raw rows/files stay local. Public chat, if enabled, must be explicit opt-in with clear disclosure; detection is defense in depth, not anonymization. Revalidate at gateway, cap size and rate, record policy version/decision/hash without payload. No alternate-provider fallback on denial. Add preflight preview and policy UI.
Acceptance: test real outbound requests for secrets, unknown fields, prompt injection, private identifiers and exact coefficients; deny unclassified data and direct worker egress. No raw prompts in logs/traces.

### 7. Contract Service
Extend axiara/contracts/ with immutable versioned algebra and SQL schemas, drafts, approval records, reviewer identity and conflict checks. SQL contract includes grain, source hash, units, timezone, joins/multiplicity, filters, aggregation, null/duplicate/tie policy, denominator and tolerance. Expose create/read/approve/revise APIs. Changing assumptions creates a new version and invalidates dependent claims.
Acceptance: ambiguous average requires approval; unauthorized approval is denied; concurrent edits do not overwrite history.

### 8. Planner
Implement a deterministic typed DAG builder, e.g. axiara/workflow/planner.py. Select only registered checks from approved contracts. Plan stages for validation, source loading, candidate generation, verification, evidence validation and report creation. Record dependency hashes, resource budgets and reason codes. Reject cycles and unknown task types. A model can suggest intent, not arbitrary executable tasks.
Acceptance: same inputs and version produce same plan; unsupported tasks do not execute.

### 9. Orchestrator
Complete axiara/workflow/ leased execution. POST /v1/runs returns 202 and ID with tenant-scoped idempotency key + request hash; conflicting reuse returns 409. Persist transitions and outbox atomically. Lease tasks with fencing token, heartbeat, bounded retries/backoff, per-tenant concurrency and stale-worker rejection. Support cancel, worker crash recovery, timeout and authenticated SSE replay with Last-Event-ID. Separate execution state from verdict. Do not pretend prewritten events are live progress.
Acceptance: kill worker mid-run, reclaim lease, prevent duplicate finalization; cancel during compute and reject late results; replay events in order.

### 10. Critic
Implement deterministic obligation coverage checks across adapters. For algebra check missing/spurious solutions and undefined branches; for SQL inspect semantic contract coverage and boundary fixtures. Return structured failed obligations and witness references. Optional model explanation cannot override checks.
Acceptance: tests demonstrate each failure class and no unchecked branch is marked proved.

### 11. Repair Engine
Extend axiara/reason/repair.py. Consume failed obligations, propose a revised answer/query with parent ID and change summary. Preserve original; require approval where intent changes. Create a new contract/run and rerun all relevant checks. Limit repair cycles, cost and timeout; stop on repeated candidate hashes. Show before/after evidence.
Acceptance: bad candidate -> counterexample -> proposal -> approved revision -> new independently checked result; rejected proposal cannot overwrite original.

### 12. Source Registry
Add source ownership, connector allowlist, license, access scope, update cadence and provenance records. Provide source registration, ingestion, snapshot inspection and approval APIs. Restrict outbound fetch to configured destinations with redirect and DNS/IP checks, byte/time limits and read-only credentials. No arbitrary URLs. Separate source trust from verification verdict.
Acceptance: cross-tenant source access denied; forbidden destinations blocked; unapproved snapshots cannot run.

### 13. Evidence Validator
Make a single trusted acceptance service (axiara/trace/evidence.py). Check tenant/run/claim ownership, scope and contract hash, artifact hashes, required signatures when configured, freshness/staleness and allowed status transitions. Enforce adapter truth ceilings; only accepted checker outputs may support verdicts. Atomic acceptance and audit.
Acceptance: mismatched scope, missing evidence, stale claim, altered payload, invalid signature and SQL PROVED_SCOPED are rejected.

### 14. Reports
Generate versioned JSON, Markdown and formula-safe CSV plus a signed manifest where configured. Include contract and source versions, assumptions, status, limitations, checker/config versions, evidence references, input hashes and reproduction commands. Clearly identify hypothetical witnesses versus observed rows. Authorized downloads only; keep prior report versions.
Acceptance: verify manifest and hashes independently; rerun pinned inputs; unsigned exports are explicitly marked unsigned.

### 15. Authentication and authorization
Preserve Better Auth registration, session and reset flow. Verify email and trusted origins. Integrate verified identity with backend authorization and workspace membership. Implement role matrix for owner/admin/reviewer/analyst/viewer and object-level checks for all resources, streams and exports. PostgreSQL FORCE RLS with non-owner NOBYPASSRLS app role, transaction-local tenant context; test pool reuse. Add invitation and membership revocation flows with audit.
Acceptance: revoked user loses access; forged identity/tenant headers fail; cross-tenant API, object and event reads fail.

### 16. Object storage
Extend axiara/storage/ and B2 adapter for content-addressed private originals, snapshots, quality reports, evidence and exports. Verify bytes on read; implement authorized scoped access, retention, deletion, lifecycle and version handling. Avoid claiming write-once storage without enforcement. Handle failed uploads and orphan cleanup; use durable metadata references. Back up metadata and artifacts consistently.
Acceptance: corrupted/missing objects fail closed; tenant A cannot read B; restore drill reproduces a report.

### 17. Frontend
Connect existing Next.js screens to authoritative APIs. Ask: distinguish chat from verified claims. New: contract editor, assumptions and privacy preview. Sources: register, ingest, quality review, approve. Runs: actual state, cancel, retry/repair, event replay/poll fallback. Evidence: claim obligations, lineage, witness, scope and stale state. Privacy: policy, decisions, audit. Reports: authorized download. Admin: roles, retention and source approvals. Use accessible status text, keyboard navigation and reduced motion; clear tenant caches on logout/switch.
Acceptance: browser E2E covers both math and data journeys, empty states, denied access and recovery. No fake progress or green badge for merely completed runs.

### 18. Operations
Provide environment-separated deployment, migrations and secrets; health/readiness checks for API, DB, queue and B2; resource limits and network policy for sandboxes; dashboards for queue age, latency, failures, timeouts, egress denials and cost. Redact telemetry. Configure alerting, backups and tested restore, key rotation, retention, incident runbooks, rate limits and rollback. CI runs typechecks, lint, unit/property/security/integration/E2E tests and dependency scans. Benchmark against model alone and direct tools; report false acceptance, abstention, coverage, latency and cost separately.
Acceptance: staging failure drills cover DB/B2/provider outages, worker crashes and unauthorized egress; restore and rollback documented and tested.

## API checklist
Implement or reconcile existing routes: POST /v1/contracts, GET /v1/contracts/{id}, POST /v1/contracts/{id}/approve; POST /v1/runs, GET /v1/runs/{id}, GET /v1/runs/{id}/events, POST /v1/runs/{id}/cancel, POST /v1/runs/{id}/revisions; GET /v1/claims/{id}/evidence; POST /v1/runs/{id}/exports and authorized download; POST/GET /v1/sources, POST /v1/sources/{id}/ingestions, GET /v1/snapshots/{id}, POST /v1/snapshots/{id}/approve; GET/PUT /v1/privacy/policy, POST /v1/privacy/preview, GET /v1/privacy/decisions and /v1/audit-events. Match frontend response schemas and document OpenAPI. Use stable errors and correlation IDs.

## Suggested delivery order
1. Establish architecture, identity mapping, private storage, migrations, service authentication and staging. Inventory route parity; do not switch production until acceptance tests pass.
2. Deliver one vertical algebra flow: contract approval, queued run, check, evidence validation, inspector and export.
3. Deliver one real-source data flow: ingestion, approval, pinned snapshot, SQL checker/oracle, report.
4. Add repair loop, full privacy gateway, lineage invalidation, signed manifests and all remaining UI.
5. Run adversarial, tenant, crash-recovery, restore and performance gates. Roll out gradually with rollback to previous version. Keep old edge verification read-only or explicitly separate during migration.

## Resource references
- Existing code: axiara/reason/, axiara/verify/{algebra,sql}/, axiara/ingestion/, axiara/contracts/, axiara/workflow/, axiara/trace/, axiara/shield/, axiara/storage/, cloudflare/src/, frontend/src/app/, tests/.
- FastAPI: https://fastapi.tiangolo.com/
- PostgreSQL RLS: https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- SymPy solveset: https://docs.sympy.org/latest/modules/solvers/solveset.html
- Z3: https://microsoft.github.io/z3guide/
- SQLGlot: https://sqlglot.com/
- DuckDB security: https://duckdb.org/docs/stable/operations_manual/securing_duckdb/overview
- DeepSeek API: https://api-docs.deepseek.com/
- NOAA GHCN Daily: https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily
- Better Auth: https://www.better-auth.com/docs
- B2 S3 API: https://www.backblaze.com/docs/cloud-storage-s3-compatible-api
- Cloudflare Workers limits: https://developers.cloudflare.com/workers/platform/limits/
- Optional container hosting reference: https://docs.cloud.google.com/run/docs/resource-model (choose based on budget and isolation needs).
- OpenTelemetry: https://opentelemetry.io/docs/security/handling-sensitive-data/

## Definition of done
Provide implementation changes, migration and deployment instructions, environment variable names without secret values, architecture/permission diagram, route parity matrix, tests and actual results. Demonstrate a real approved source calculation and a guarded algebra counterexample/repair. Explicitly list unimplemented capabilities and deployment verification evidence. Do not claim production completion on the basis of local tests alone.

## Prompt to paste into Antigravity
Implement this brief in the existing Axiara repository. Start by inspecting git status and the current Python, Cloudflare and frontend implementations. Preserve user changes. Produce a gap/route matrix, then implement the delivery phases incrementally with tests. Prefer the Python reference as the single authoritative verification backend and preserve Better Auth at the edge with independently authenticated backend authorization. Do not deploy or modify live data without an explicit deployment step and rollback plan. For each phase report files changed, tests run, failures and remaining blockers. Never invent data or mark unverified output as proved.
