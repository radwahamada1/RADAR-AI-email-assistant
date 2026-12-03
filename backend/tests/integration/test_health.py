from collections.abc import AsyncIterator

import httpx
import pytest
from asgi_lifespan import LifespanManager

from app.main import create_app
from app.services import health_service
from tests.conftest import make_settings

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(migrated_db: str) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(make_settings())
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def test_ready_when_database_migrated(client: httpx.AsyncClient):
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "checks": {"database": True, "migrations": True}}


async def test_not_ready_when_schema_behind(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(health_service, "expected_revision", lambda: "9999")
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"] == {"database": True, "migrations": False}
    assert "9999" not in r.text  # revisions are not exposed


async def test_not_ready_when_database_unreachable():
    app = create_app(make_settings(database_url="postgresql+asyncpg://x:y@127.0.0.1:1/none"))
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.get("/api/v1/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["database"] is False
