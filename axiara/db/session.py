"""SQLAlchemy engine and session management with pooled RLS safety."""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from axiara.config import get_settings

logger = logging.getLogger("axiara.db")

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def create_axiara_engine(database_url: str, pool_size: int = 10, max_overflow: int = 10) -> Engine:
    engine = create_engine(
        database_url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
        connect_args={
            "options": (
                "-c statement_timeout=30000 "
                "-c lock_timeout=5000 "
                "-c idle_in_transaction_session_timeout=30000"
            )
        },
        future=True,
    )

    @event.listens_for(engine, "reset")
    def _reset_rls_on_checkin(dbapi_conn, connection_record, reset_state) -> None:
        # Defense in depth: ensure no session-level RLS GUC survives checkin,
        # without ever leaving a psycopg3 connection idle-in-transaction.
        if getattr(reset_state, "terminate_only", False):
            return
        try:
            if not getattr(reset_state, "transaction_was_reset", False):
                dbapi_conn.rollback()
            prev_ac = dbapi_conn.autocommit
            dbapi_conn.autocommit = True
            try:
                with dbapi_conn.cursor() as cur:
                    cur.execute("RESET app.tenant_id")
                    cur.execute("RESET app.actor_id")
            finally:
                dbapi_conn.autocommit = prev_ac
        except Exception as exc:
            logger.warning("RLS pool reset failed; invalidating connection (%s)", type(exc).__name__)
            connection_record.invalidate(exc)

    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_axiara_engine(
            settings.database_url,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )
    return _session_factory


def configure_database(engine: Engine) -> None:
    """Override the global engine/sessionmaker (used by tests & multi-worker entrypoints)."""
    global _engine, _session_factory
    _engine = engine
    _session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )


def get_db() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
