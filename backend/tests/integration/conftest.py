from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.main import create_app
from app.security.vault import generate_key_b64
from tests.conftest import make_settings
from tests.fakes.google import CLIENT_ID, CLIENT_SECRET, REDIRECT_URI, FakeGoogle, fake_google

TEST_KEYS = f"v1:{generate_key_b64()}"


@pytest.fixture(autouse=True)
async def _clean_tables(engine: AsyncEngine) -> AsyncIterator[None]:
    """Each integration test starts and ends with empty tables."""
    yield
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE jobs, sessions, oauth_states, audit_logs, users RESTART IDENTITY CASCADE"
            )
        )


def google_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "google_client_id": CLIENT_ID,
        "google_client_secret": CLIENT_SECRET,
        "google_redirect_uris": REDIRECT_URI,
        "token_keys": TEST_KEYS,
        "token_active_key": "v1",
    }
    values.update(overrides)
    return make_settings(**values)


@pytest.fixture
def google() -> Iterator[FakeGoogle]:
    with fake_google() as fake:
        yield fake


@pytest.fixture
async def app(engine: AsyncEngine) -> AsyncIterator[FastAPI]:
    application = create_app(google_settings())
    async with LifespanManager(application) as manager:
        yield manager.app  # type: ignore[misc]


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
