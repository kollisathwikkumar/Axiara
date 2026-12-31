"""Real PostgreSQL 17 + FORCE ROW LEVEL SECURITY test fixtures."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from axiara.api.app import create_app
from axiara.auth.oidc import mint_dev_token
from axiara.config import reset_settings_cache
from axiara.db.session import configure_database

TEST_DB_NAME = os.environ.get("AXIARA_TEST_DB_NAME", "axiara_test")
if not __import__("re").fullmatch(r"axiara_test(?:_[a-z0-9_]+)?", TEST_DB_NAME):
    raise ValueError("Invalid isolated test database name")
MIGRATOR_ROLE = "axiara_migrator_test"
MIGRATOR_PW = "axiara_mig_pw_local"
APP_ROLE = "axiara_app_test"
APP_PW = "axiara_app_pw_local"


def _bootstrap_test_db() -> tuple[str, str]:
    """Ensure axiara_test DB, owner role, and non-superuser NOBYPASSRLS app role exist."""
    # Connect as current local superuser (chipichipi on Homebrew PG17)
    with psycopg.connect(dbname="postgres", autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (MIGRATOR_ROLE,))
        if not cur.fetchone():
            cur.execute(
                f"CREATE ROLE {MIGRATOR_ROLE} LOGIN PASSWORD '{MIGRATOR_PW}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
            )
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_ROLE,))
        if not cur.fetchone():
            cur.execute(
                f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PW}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
            )
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB_NAME,))
        if not cur.fetchone():
            cur.execute(f"CREATE DATABASE {TEST_DB_NAME} OWNER {MIGRATOR_ROLE}")

    mig_url = f"postgresql+psycopg://{MIGRATOR_ROLE}:{MIGRATOR_PW}@localhost:5432/{TEST_DB_NAME}"
    app_url = f"postgresql+psycopg://{APP_ROLE}:{APP_PW}@localhost:5432/{TEST_DB_NAME}"

    # Reset schema cleanly via migrator and run Alembic upgrade head
    with (
        psycopg.connect(f"postgresql://{MIGRATOR_ROLE}:{MIGRATOR_PW}@localhost:5432/{TEST_DB_NAME}", autocommit=True) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")

    env = {**os.environ, "AXIARA_MIGRATION_DATABASE_URL": mig_url}
    res = subprocess.run(
        [str(Path(".venv/bin/alembic")), "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Alembic migration failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}")

    # Grant DML-only privileges to app role (app role does NOT own tables and has NOBYPASSRLS!)
    with (
        psycopg.connect(f"postgresql://{MIGRATOR_ROLE}:{MIGRATOR_PW}@localhost:5432/{TEST_DB_NAME}", autocommit=True) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
        cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
        cur.execute(f"REVOKE ALL ON TABLE task_queue_index FROM {APP_ROLE}")
        cur.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
        cur.execute(f"GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {APP_ROLE}")

    return mig_url, app_url


@pytest.fixture(scope="session")
def test_db_urls(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    storage_dir = tmp_path_factory.mktemp("axiara_storage")
    mig_url, app_url = _bootstrap_test_db()
    os.environ["AXIARA_ENV"] = "test"
    os.environ["AXIARA_DATABASE_URL"] = app_url
    os.environ["AXIARA_MIGRATION_DATABASE_URL"] = mig_url
    os.environ["AXIARA_OBJECT_STORE_DIR"] = str(storage_dir)
    os.environ["AXIARA_ENABLE_DEV_AUTH"] = "true"
    os.environ["AXIARA_DEEPSEEK_API_KEY"] = ""
    reset_settings_cache()

    app_engine = create_engine(app_url, pool_size=5, max_overflow=5, pool_pre_ping=True, future=True)
    configure_database(app_engine)
    return mig_url, app_url


@pytest.fixture()
def client(test_db_urls: tuple[str, str]) -> TestClient:
    app = create_app()
    return TestClient(app)


@pytest.fixture()
def app_engine(test_db_urls: tuple[str, str]):
    _, app_url = test_db_urls
    eng = create_engine(app_url, pool_size=5, max_overflow=5, pool_pre_ping=True, future=True)
    yield eng
    eng.dispose()


@pytest.fixture()
def mig_engine(test_db_urls: tuple[str, str]):
    mig_url, _ = test_db_urls
    eng = create_engine(mig_url, pool_size=2, max_overflow=2, future=True)
    yield eng
    eng.dispose()


def auth_headers(user_id: str, workspace_id: str | None = None, email: str | None = None) -> dict[str, str]:
    from axiara.config import get_settings

    token = mint_dev_token(settings=get_settings(), user_id=user_id, email=email)
    headers = {"Authorization": f"Bearer {token}"}
    if workspace_id is not None:
        headers["X-Workspace-Id"] = workspace_id
    return headers


def create_workspace_for(client: TestClient, user_id: str, slug: str, name: str) -> dict[str, Any]:
    resp = client.post(
        "/v1/workspaces",
        headers=auth_headers(user_id, email=f"{user_id}@example.test"),
        json={"slug": slug, "name": name},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.fixture()
def rls_check(app_engine):
    def _verify_role_is_non_privileged() -> dict[str, Any]:
        with app_engine.connect() as conn:
            row = conn.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            ).one()
            return {"rolsuper": bool(row[0]), "rolbypassrls": bool(row[1])}

    return _verify_role_is_non_privileged
