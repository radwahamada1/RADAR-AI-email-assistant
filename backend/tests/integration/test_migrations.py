import pytest

from tests.conftest import run_alembic

pytestmark = pytest.mark.integration


def test_downgrade_to_base_and_upgrade_again(migrated_db: str):
    run_alembic("downgrade", "base")
    assert run_alembic("current").stdout.strip() == ""
    run_alembic("upgrade", "head")
    assert "0004 (head)" in run_alembic("current").stdout


async def test_0004_keeps_existing_rows_and_backfills_read_state(migrated_db: str):
    """Upgrading a database that already holds data (as the user's does) must keep every row,
    give new columns their defaults, and mark already-delivered notifications as read."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    run_alembic("downgrade", "0003")
    engine = create_async_engine(migrated_db)
    try:
        async with engine.begin() as conn:
            uid = (
                await conn.execute(
                    text(
                        "INSERT INTO users (id, google_sub, primary_email) "
                        "VALUES (gen_random_uuid(), 'mig-sub', 'mig@example.com') RETURNING id"
                    )
                )
            ).scalar_one()
            await conn.execute(
                text(
                    "INSERT INTO tasks (id, user_id, title, dedup_key) "
                    "VALUES (gen_random_uuid(), :u, 'Old task', 'k1')"
                ),
                {"u": uid},
            )
            await conn.execute(
                text(
                    "INSERT INTO notifications (id, user_id, kind, title, body, dedup_key, "
                    "delivered_at) VALUES (gen_random_uuid(), :u, 'task_due', 't', 'b', 'n1', now()),"
                    " (gen_random_uuid(), :u, 'task_due', 't', 'b', 'n2', NULL)"
                ),
                {"u": uid},
            )
            await conn.execute(
                text("INSERT INTO user_preferences (user_id) VALUES (:u)"), {"u": uid}
            )
        run_alembic("upgrade", "head")
        async with engine.connect() as conn:
            task = (
                await conn.execute(text("SELECT title, category, user_edited FROM tasks"))
            ).one()
            assert tuple(task) == ("Old task", "other", False)
            read = (
                await conn.execute(
                    text("SELECT dedup_key, read_at IS NOT NULL FROM notifications ORDER BY 1")
                )
            ).all()
            assert [tuple(r) for r in read] == [("n1", True), ("n2", False)]
            prefs = (
                await conn.execute(
                    text("SELECT theme, cleanup_enabled, cleanup_categories FROM user_preferences")
                )
            ).one()
            assert tuple(prefs) == ("system", False, ["promotions", "social", "updates"])
    finally:
        run_alembic("upgrade", "head")
        async with engine.begin() as conn:  # leave the shared test database as we found it
            await conn.execute(text("DELETE FROM users WHERE google_sub = 'mig-sub'"))
        await engine.dispose()


def test_orm_models_match_migrations(migrated_db: str):
    # `alembic check` fails if autogenerate would produce any operation, i.e. the hand-written
    # migrations and the ORM models have drifted apart.
    result = run_alembic("check")
    assert "No new upgrade operations detected" in result.stdout + result.stderr
