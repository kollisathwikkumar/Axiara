# Axiara

Evidence-first verification workspace built around one clean AI experience, powered by four separated backend boundaries:

- **Axiara Reason** — Plain-English interpreter (`POST /v1/ask`), DeepSeek OpenAI-compatible adapter, dedicated egress gateway, strict JSON proposal validation, and deterministic local-only fallback.
- **Axiara Verify** — Independent verification engines:
  - **Algebra:** restricted AST grammar (no `eval` / no raw `sympify`), SymPy summary, Kleene 3-valued Z3 checks, exact `fractions.Fraction` witness re-evaluation, and isolated subprocess worker.
  - **SQL / Data:** strict class-based SQLGlot AST allowlist, locked-down DuckDB subprocess, independent pure-Python reference oracle (including NOAA GHCN-Daily), and synthetic adversarial boundary checks.
- **Axiara Trace** — Evidence validator, lineage DAG with downstream invalidation, HKDF-signed manifests, redacted audit logs, durable monotonic `run_events` SSE replay, and versioned JSON/Markdown/formula-safe CSV exports.
- **Axiara Shield** — Default-deny positive allowlist projection, NFKC/zero-width-normalized secret/PII/internal-URL/prompt-injection detector, versioned privacy policies, payload-free decision records, and egress preview.

## Quick Start

1. Copy `.env.example` to `.env` and configure secrets.
   - Leave `AXIARA_DEEPSEEK_API_KEY` empty to run in full **local-only / Private** mode.
   - Set `AXIARA_DEEPSEEK_API_KEY` when ready to enable external proposals behind **Axiara Shield**.
2. Start the backend (`http://127.0.0.1:8000`):
   ```bash
   make serve
   ```
3. Start the frontend (`http://127.0.0.1:3000`):
   ```bash
   make web
   ```
4. Open **Axiara** at `http://127.0.0.1:3000/`.
   - **Workspace / Ask:** `/ask`
   - **Security & Privacy:** `/privacy`
   - **Connected Sources:** `/sources`
   - **Advanced Verification:** `/new`
   - **Legal (Privacy & Terms):** `/legal/privacy`, `/legal/terms`
   - **OpenAPI Docs (non-production):** `http://127.0.0.1:8000/docs`

## Verification Commands

```bash
make test      # Full unit, property (Hypothesis), integration (PG17 + RLS), security & reliability tests
make lint      # ruff + mypy
make security  # bandit static security scan
```
