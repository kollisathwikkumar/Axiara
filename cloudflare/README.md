# Axiara on Cloudflare

The Workers Free deployment is a **partial migration**, not a replacement for
the complete Python verifier. The Python implementation remains the reference.

## Live services

- Workspace: https://axiara-workspace.pages.dev
- Worker health: https://axiara-api.sathwikkumar271.workers.dev/health
- D1: `axiara-production`; migrations 0001–0003 are applied.
- Better Auth now handles email/password sessions in D1. Cloudflare Access
  applications for Axiara were removed; the static shell is public, while
  workspace data requires a verified Better Auth session and membership.
- The initial owner invitation is stored outside the repository under
  `~/.config/axiara/invites/`. Choose **Have an invitation? Activate account**.
  Invitations expire after seven days and can be used once.
- Legacy owner membership is transferred only through an administrator-issued
  invitation bound to the verified legacy identity. Existing audit IDs remain
  unchanged.
- `@better-auth/infra` is installed. Its dashboard plugin is enabled only when
  the `BETTER_AUTH_API_KEY` Worker secret is set. Dashboard routes are proxied
  through `/api/auth/dash/*` and require the plugin's signed JWT validation.
  Dashboard connectivity must also be verified from Better Auth Infrastructure.
- R2 is intentionally skipped. No custom DNS zone was configured.

## Available

Workspace creation/listing, privacy policy storage, restricted single-variable
algebra checks, exact counterexample search, run history, evidence hashes and
unsigned JSON/Markdown/CSV exports. Try `Check x² = 4 with answer x = 2`.
The polynomial proof fragment checks proportional differences over real numbers;
unsupported expressions and parameters return UNKNOWN rather than a proof.
Exports are not signed manifests. General chat uses DeepSeek automatically
when workspace policy approves it.

## Configure DeepSeek chat

1. Create an API key at https://platform.deepseek.com/api_keys.
2. In Cloudflare, open Workers & Pages → axiara-api → Settings → Variables
   and Secrets. Add a **Secret** named `DEEPSEEK_API_KEY` with the key as its
   value. Deploy. Optionally set `DEEPSEEK_MODEL` to `deepseek-v4-pro`;
   the default is `deepseek-flash`.
3. As a workspace owner, open Shield & privacy in Axiara, enable both
   external inference and public chat, and save the policy.
4. In Ask, submit your question. Only submit public,
   non-sensitive prompts and history. The UI reports the answer source.

The Worker checks policy, scans the outgoing text, limits requests per user
and does not send attachments. Scanning is not a guarantee that text is
non-sensitive. Provider usage is billed by DeepSeek. Explicit local-only requests
from older clients never call the LLM. Algebra verification remains local; no knowledge base or web search
is connected. The connection indicator checks key presence, not key validity.

## Still required for full parity

Parameterized/rational guarded proofs, inequalities, full SQL/CSV validation
and execution, source ingestion and snapshots, signed evidence and lineage,
full contracts/run APIs, external verification inference and the remaining audit/privacy
endpoints are not ported. The advanced/source screens therefore do not yet
provide the full original workflow. Production parity requires implementation
and independent parity/security testing against the Python reference.

## Build and deploy

```sh
cd cloudflare
npm ci
npm run typecheck
npm test
cf build
cf deploy --prebuilt --provision=false

cd ../frontend
npm ci
npm run typecheck
CF_PAGES_BUILD=1 npm run build
CI=true npx --yes wrangler@4 pages deploy out --project-name=axiara-workspace --branch=main --commit-dirty=true
```

Apply new D1 migrations before deploying code that depends on them. The Pages
Functions bridge forwards Better Auth cookies to the configured Worker origin.
Do not expose session cookies or accept unverified identities. The Pages bridge
enforces same-origin mutations; the Worker validates sessions and membership.

## Authentication administration

The Worker requires a random `BETTER_AUTH_SECRET` secret (at least 32 characters).
Never commit it. Rotating it invalidates existing sessions.

Issue an invitation from an authenticated administrator terminal:

```sh
cd cloudflare
node scripts/create-invite.mjs user@example.com
```

The script prints the path of a mode-0600 invitation file. Deliver its contents
privately to the intended recipient. For a verified legacy Access owner, pass
the exact legacy user ID as the second argument to transfer that identity's
matching-email memberships. Only issue such invitations after verifying the
recipient's identity. Public registrations now use email verification.

Password reset and verification use the Better Auth Infra email service.
The optional Infrastructure dashboard requires your own API key; see
https://better-auth.com/docs/infrastructure/getting-started .

## Production authentication

The canonical application is https://axiara-workspace.pages.dev. Better Auth
stores users, sessions, accounts and reset tokens in D1. Users can register with name, email and password and verify their email. Google
OAuth can create an account or link an existing verified email.

To enable Google OAuth, create a Google Cloud **Web application** OAuth client
for Axiara, configure the consent screen and publish it as appropriate. Add
this exact authorized redirect URI:

```
https://axiara-workspace.pages.dev/api/auth/callback/google
```

Set the following Worker secrets through your secure secret-management
workflow, without committing their values:
- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`

Google sign-in becomes available once both are set. In Google testing
mode, only configured test users can authorize. Password reset uses the
Better Auth Infra `reset-password` email template and the existing
`BETTER_AUTH_API_KEY`; configure and verify email delivery in the Better Auth
dashboard. A configured key alone does not establish successful delivery.
Reset links expire after one hour and successful resets revoke existing sessions.
