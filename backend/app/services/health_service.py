"""Readiness checks: database reachable and schema migrated to the expected revision."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def migrations_dir() -> Path:
    """Locate the Alembic scripts: explicit env var, source checkout, or the working directory
    (the container image runs from /app/backend, where migrations/ is copied)."""
    candidates = [
        os.environ.get("RADAR_MIGRATIONS_DIR"),
        Path(__file__).resolve().parents[2] / "migrations",
        Path.cwd() / "migrations",
    ]
    for candidate in candidates:
        if candidate and (Path(candidate) / "env.py").is_file():
            return Path(candidate)
    raise RuntimeError("Alembic migrations directory not found; set RADAR_MIGRATIONS_DIR")


@lru_cache(maxsize=1)
def expected_revision() -> str | None:
    config = Config()
    config.set_main_option("script_location", str(migrations_dir()))
    return ScriptDirectory.from_config(config).get_current_head()


@dataclass(frozen=True, slots=True)
class ReadinessReport:
    database: bool
    migrations: bool
    current_revision: str | None
    expected_revision: str | None

    @property
    def ready(self) -> bool:
        return self.database and self.migrations


async def check_readiness(session: AsyncSession) -> ReadinessReport:
    expected = expected_revision()
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        return ReadinessReport(False, False, None, expected)
    try:
        current = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar()
    except Exception:
        current = None
    return ReadinessReport(True, current == expected, current, expected)
