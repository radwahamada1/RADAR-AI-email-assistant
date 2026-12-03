"""Shared test fixtures.

Integration tests need a disposable PostgreSQL database given by ``RADAR_TEST_DATABASE_URL``
(the whole ``public`` schema is dropped and recreated). They are skipped if it is unset, so unit
tests can run anywhere.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Environment, Settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_DB_URL = os.environ.get("RADAR_TEST_DATABASE_URL")
# A syntactically valid URL for unit tests that never connect.
UNUSED_DB_URL = "postgresql+asyncpg://unused:unused@127.0.0.1:1/unused"


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": Environment.TEST,
        "database_url": TEST_DB_URL or UNUSED_DB_URL,
        "log_json": True,
        "log_level": "INFO",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def run_alembic(*args: str) -> subprocess.CompletedProcess[str]:
    assert TEST_DB_URL, "RADAR_TEST_DATABASE_URL is required"
    env = {**os.environ, "RADAR_DATABASE_URL": TEST_DB_URL}
    return subprocess.run(  # noqa: S603 — fixed argv, test-only
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    skip = pytest.mark.skip(reason="RADAR_TEST_DATABASE_URL not set")
    for item in items:
        if "integration" in item.keywords and not TEST_DB_URL:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def migrated_db() -> Iterator[str]:
    """Reset the test database schema and migrate it to head once per session."""

    async def reset() -> None:
        engine = create_async_engine(TEST_DB_URL or "")
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    # Run in a separate thread so it never collides with pytest-asyncio's running loop.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, reset()).result()
    run_alembic("upgrade", "head")
    yield TEST_DB_URL or ""


@pytest.fixture(scope="session")
async def engine(migrated_db: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(migrated_db, pool_size=5)
    yield eng
    await eng.dispose()


@pytest.fixture(scope="session")
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
