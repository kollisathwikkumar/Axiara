"""Transaction-local limits and tenant context work with pooled connections."""

from sqlalchemy import text

from axiara.db.session import create_axiara_engine


def test_transaction_local_limits_and_context(test_db_urls: tuple[str, str]) -> None:
    _, app_url = test_db_urls
    engine = create_axiara_engine(app_url, pool_size=1, max_overflow=0)
    try:
        with engine.begin() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "30s"
            assert conn.execute(text("SHOW lock_timeout")).scalar_one() == "5s"
            conn.execute(text("SELECT set_config('app.tenant_id', 'test-tenant', true)"))
        with engine.begin() as conn:
            assert conn.execute(
                text("SELECT current_setting('app.tenant_id', true)")
            ).scalar_one() in (None, "")
    finally:
        engine.dispose()
