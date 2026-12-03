"""Error model, middleware and liveness, exercised through the real app (no database)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel

from app.core.errors import NotFoundError
from app.main import create_app
from tests.conftest import make_settings


class Echo(BaseModel):
    name: str


@pytest.fixture
def app() -> FastAPI:
    app = create_app(make_settings(max_request_bytes=1024, allowed_origins="chrome-extension://ok"))

    @app.get("/_test/missing")
    async def missing() -> None:
        raise NotFoundError("Email not found")

    @app.get("/_test/boom")
    async def boom() -> None:
        raise RuntimeError("db password is hunter2")

    @app.post("/_test/echo")
    async def echo(item: Echo) -> Echo:
        return item

    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_liveness(client: httpx.AsyncClient):
    r = await client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_request_id_and_security_headers(client: httpx.AsyncClient):
    r = await client.get("/api/v1/health")
    assert len(r.headers["x-request-id"]) >= 8
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


async def test_valid_incoming_request_id_is_propagated(client: httpx.AsyncClient):
    r = await client.get("/api/v1/health", headers={"X-Request-ID": "abcd-1234-efgh"})
    assert r.headers["x-request-id"] == "abcd-1234-efgh"
    r = await client.get("/api/v1/health", headers={"X-Request-ID": "<script>"})
    assert r.headers["x-request-id"] != "<script>"


async def test_app_error_is_problem_json(client: httpx.AsyncClient):
    r = await client.get("/_test/missing")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert body["code"] == "not_found"
    assert body["detail"] == "Email not found"
    assert body["request_id"] == r.headers["x-request-id"]


async def test_unhandled_error_hides_internals(client: httpx.AsyncClient):
    r = await client.get("/_test/boom")
    assert r.status_code == 500
    assert r.json()["code"] == "internal_error"
    assert "hunter2" not in r.text


async def test_validation_error_does_not_echo_input(client: httpx.AsyncClient):
    r = await client.post("/_test/echo", json={"name": 123, "secret": "do-not-echo"})
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    assert "do-not-echo" not in r.text


async def test_unknown_route_is_problem_json(client: httpx.AsyncClient):
    r = await client.get("/nope")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


async def test_body_over_limit_rejected_by_content_length(client: httpx.AsyncClient):
    r = await client.post(
        "/_test/echo", content=b"x" * 2048, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413
    assert r.json()["code"] == "payload_too_large"


async def test_chunked_body_over_limit_rejected(client: httpx.AsyncClient):
    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(4):
            yield b"y" * 512

    r = await client.post(
        "/_test/echo", content=chunks(), headers={"content-type": "application/json"}
    )
    assert r.status_code == 413


async def test_body_under_limit_accepted(client: httpx.AsyncClient):
    r = await client.post("/_test/echo", json={"name": "radar"})
    assert r.status_code == 200
    assert r.json() == {"name": "radar"}


async def test_cors_allows_only_configured_origin(client: httpx.AsyncClient):
    preflight = {"Access-Control-Request-Method": "GET"}
    ok = await client.options(
        "/api/v1/health", headers={"Origin": "chrome-extension://ok", **preflight}
    )
    assert ok.headers.get("access-control-allow-origin") == "chrome-extension://ok"
    bad = await client.options(
        "/api/v1/health", headers={"Origin": "https://evil.test", **preflight}
    )
    assert "access-control-allow-origin" not in bad.headers
