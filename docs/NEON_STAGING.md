# Neon PostgreSQL staging

The `axiara-staging` Neon project uses PostgreSQL 17. The Alembic schema is
at `0006_production_hardening`. Runtime connections use the pooled endpoint
with the restricted `axiara_app` role; migrations use the direct endpoint
with `axiara_migrator`. B2 and production Cloudflare settings are unchanged.

## Local development against Neon

The credentials are in the local, git-ignored `.env.neon.staging` (mode 0600).
Do not commit it or send its contents to the browser. It enables **development
authentication** and local artifact storage, so use it only for local testing.
In each terminal, from the repository root:

```sh
set -a
source .env.neon.staging
set +a
make serve
```

For the worker, repeat the first three commands then run `make worker`.
The frontend can run separately with `make web`. These commands do not
switch the live Cloudflare deployment to Neon.

## Migrations

Load the same environment and run `.venv/bin/alembic current`. Review and
rehearse migrations on a separate branch before `.venv/bin/alembic upgrade head`.
After new migrations, review runtime grants: do not grant direct access to
`task_queue_index` or write access to `alembic_version`. Grant the app role
only the required table and function privileges. The migrator owns schema
objects; the app role must not own them or have BYPASSRLS.

## Pooler compatibility

The SQLAlchemy engine uses `SET LOCAL` for timeouts and transaction-local
tenant context, not startup `options` or session-level resets. Use direct
connections for migrations and backup/restore. Test RLS with the restricted
role after every migration. Keep production secrets in the hosting secret
manager, not this development environment file.
