"""Google sign-in and RADAR session lifecycle against a fake Google (respx)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.main import create_app
from tests.conftest import make_settings
from tests.fakes.google import CLIENT_SECRET, REDIRECT_URI, FakeGoogle
from tests.integration.conftest import google_settings

pytestmark = pytest.mark.integration

Factory = async_sessionmaker[AsyncSession]


async def start(client: httpx.AsyncClient) -> tuple[str, dict[str, list[str]]]:
    r = await client.post("/api/v1/auth/google/start", json={"redirect_uri": REDIRECT_URI})
    assert r.status_code == 200, r.text
    body = r.json()
    params = parse_qs(urlparse(body["authorization_url"]).query)
    return body["state"], params


async def sign_in(client: httpx.AsyncClient) -> dict[str, Any]:
    state, _ = await start(client)
    r = await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "4/fake-code", "state": state, "redirect_uri": REDIRECT_URI},
    )
    assert r.status_code == 200, r.text
    return dict(r.json())


async def scalar(factory: Factory, sql: str, **params: Any) -> Any:
    async with factory() as s:
        return (await s.execute(text(sql), params)).scalar()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- start ---------------------------------------------------------------------------------


async def test_start_builds_pkce_offline_consent_url(
    client: httpx.AsyncClient, session_factory: Factory
):
    state, params = await start(client)
    assert params["state"] == [state]
    assert params["redirect_uri"] == [REDIRECT_URI]
    assert params["code_challenge_method"] == ["S256"]
    assert len(params["code_challenge"][0]) == 43
    assert params["access_type"] == ["offline"]
    assert params["response_type"] == ["code"]
    scopes = params["scope"][0].split()
    assert "https://www.googleapis.com/auth/gmail.readonly" in scopes
    assert not any("gmail.modify" in s or "gmail.send" in s for s in scopes)  # least privilege
    # The state is stored only as a hash, and the PKCE verifier only encrypted.
    raw = await scalar(
        session_factory,
        "SELECT encode(state_hash, 'hex') || encode(code_verifier_ciphertext, 'escape') "
        "FROM oauth_states",
    )
    assert state not in raw


async def test_start_rejects_unregistered_redirect_uri(client: httpx.AsyncClient):
    r = await client.post(
        "/api/v1/auth/google/start", json={"redirect_uri": f"https://{'b' * 32}.chromiumapp.org/"}
    )
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_oauth_state"


async def test_google_not_configured_returns_503(engine: Any):
    app = create_app(make_settings())
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.post("/api/v1/auth/google/start", json={"redirect_uri": REDIRECT_URI})
    assert r.status_code == 503
    assert r.json()["code"] == "google_not_configured"


# --- callback --------------------------------------------------------------------------------


async def test_callback_creates_user_account_encrypted_credential_and_sync_job(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: Factory
):
    tokens = await sign_in(client)
    assert tokens["access_token"].startswith("rdr_at_")
    assert tokens["refresh_token"].startswith("rdr_rt_")
    assert tokens["user"]["email"] == "ada@example.com"

    # Code exchanged server-side with secret + PKCE verifier.
    exchange = google.token_requests[0]
    assert exchange["grant_type"] == ["authorization_code"]
    assert exchange["client_secret"] == ["test-client-secret"]
    assert len(exchange["code_verifier"][0]) >= 43

    assert await scalar(session_factory, "SELECT count(*) FROM users") == 1
    assert await scalar(session_factory, "SELECT count(*) FROM connected_accounts") == 1
    raw_cred = await scalar(
        session_factory, "SELECT encode(refresh_token_ciphertext, 'escape') FROM oauth_credentials"
    )
    assert "fake-refresh-token" not in raw_cred  # never stored in plaintext
    assert (
        await scalar(session_factory, "SELECT kind FROM jobs WHERE status = 'queued'")
        == "gmail.initial_sync"
    )
    assert await scalar(session_factory, "SELECT event_type FROM audit_logs") == "account.connected"
    # Session tokens are stored only as hashes.
    assert (
        await scalar(
            session_factory,
            "SELECT count(*) FROM sessions WHERE encode(access_token_hash, 'escape') LIKE :t",
            t=f"%{tokens['access_token']}%",
        )
        == 0
    )


async def test_state_is_single_use(client: httpx.AsyncClient, google: FakeGoogle):
    state, _ = await start(client)
    body = {"code": "4/fake-code", "state": state, "redirect_uri": REDIRECT_URI}
    assert (await client.post("/api/v1/auth/google/callback", json=body)).status_code == 200
    replay = await client.post("/api/v1/auth/google/callback", json=body)
    assert replay.status_code == 400
    assert replay.json()["code"] == "invalid_oauth_state"


async def test_state_stays_consumed_when_exchange_fails(
    client: httpx.AsyncClient, google: FakeGoogle
):
    google.exchange_error = (500, {"error": "backend_error"})
    state, _ = await start(client)
    body = {"code": "4/fake-code", "state": state, "redirect_uri": REDIRECT_URI}
    assert (await client.post("/api/v1/auth/google/callback", json=body)).status_code == 502
    google.exchange_error = None
    retry = await client.post("/api/v1/auth/google/callback", json=body)
    assert retry.status_code == 400  # user must restart sign-in; state cannot be replayed


@pytest.mark.parametrize("variant", ["unknown_state", "wrong_redirect", "expired"])
async def test_callback_rejects_bad_state(
    variant: str, client: httpx.AsyncClient, google: FakeGoogle, session_factory: Factory
):
    state, _ = await start(client)
    redirect = REDIRECT_URI
    if variant == "unknown_state":
        state = "x" * 43
    elif variant == "wrong_redirect":
        redirect = f"https://{'c' * 32}.chromiumapp.org/"
    else:
        async with session_factory() as s, s.begin():
            await s.execute(text("UPDATE oauth_states SET expires_at = now() - interval '1 min'"))
    r = await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "4/fake-code", "state": state, "redirect_uri": redirect},
    )
    assert r.status_code == 400
    assert google.token_requests == []  # never reached Google


async def test_missing_gmail_scope_is_rejected_and_grant_revoked(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: Factory
):
    google.scope = "openid email profile"  # user unticked Gmail on the consent screen
    state, _ = await start(client)
    r = await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "4/fake-code", "state": state, "redirect_uri": REDIRECT_URI},
    )
    assert r.status_code == 403
    assert r.json()["code"] == "scope_required"
    assert google.revoked == ["1//fake-refresh-token-abcdefghij"]
    assert await scalar(session_factory, "SELECT count(*) FROM connected_accounts") == 0


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"aud": "someone-else"}, "id_token_audience"),
        ({"iss": "https://evil.test"}, "id_token_audience"),
        ({"email_verified": False}, "email_not_verified"),
        ({"exp": 1}, "id_token_expired_check_clock"),
    ],
)
async def test_invalid_id_token_is_rejected(
    overrides: dict[str, Any], reason: str, client: httpx.AsyncClient, google: FakeGoogle
):
    google.id_token_overrides = overrides
    state, _ = await start(client)
    r = await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "4/fake-code", "state": state, "redirect_uri": REDIRECT_URI},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_oauth_state" and r.json()["reason"] == reason


@pytest.mark.parametrize(
    ("error", "status", "code", "reason"),
    [
        ((400, {"error": "invalid_grant"}), 400, "invalid_oauth_state", "invalid_grant"),
        ((500, {"error": "backend_error"}), 502, "upstream_error", "backend_error"),
        ((401, {"error": "invalid_client"}), 502, "google_client_misconfigured", "invalid_client"),
        (
            (400, {"error": "redirect_uri_mismatch"}),
            502,
            "google_client_misconfigured",
            "redirect_uri_mismatch",
        ),
        (
            (400, {"error": "unauthorized_client"}),
            502,
            "google_client_misconfigured",
            "unauthorized_client",
        ),
    ],
)
async def test_google_exchange_errors(
    error: tuple[int, dict[str, Any]],
    status: int,
    code: str,
    reason: str,
    client: httpx.AsyncClient,
    google: FakeGoogle,
):
    """The caller learns which part of the exchange failed (Google's error code, never secrets)."""
    google.exchange_error = error
    state, _ = await start(client)
    r = await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "4/fake-code", "state": state, "redirect_uri": REDIRECT_URI},
    )
    assert r.status_code == status
    assert r.json()["code"] == code and r.json()["reason"] == reason
    assert "fake-code" not in r.text and CLIENT_SECRET not in r.text


async def test_tls_failure_reaching_google_is_reported(
    client: httpx.AsyncClient, google: FakeGoogle
):
    from structlog.testing import capture_logs

    google.exchange_exception = httpx.ConnectError(
        "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer"
    )
    state, _ = await start(client)
    with capture_logs() as logs:
        r = await client.post(
            "/api/v1/auth/google/callback",
            json={"code": "4/fake-code", "state": state, "redirect_uri": REDIRECT_URI},
        )
    assert r.status_code == 502
    assert r.json()["reason"] == "tls_certificate_verify_failed"
    events = [e for e in logs if e["event"] == "oauth_exchange_failed"]
    assert events == [
        {
            "event": "oauth_exchange_failed",
            "category": "google_unreachable",
            "reason": "tls_certificate_verify_failed",
            "log_level": "warning",
        }
    ]
    assert "fake-code" not in str(logs) and CLIENT_SECRET not in str(logs)


@pytest.mark.parametrize(
    ("variant", "reason"),
    [
        ("unknown_state", "state_unknown_expired_or_used"),
        ("wrong_redirect", "redirect_uri_differs_from_start"),
    ],
)
async def test_bad_state_reports_reason(
    variant: str, reason: str, client: httpx.AsyncClient, google: FakeGoogle
):
    state, _ = await start(client)
    redirect = REDIRECT_URI
    if variant == "unknown_state":
        state = "x" * 43
    else:
        redirect = f"https://{'c' * 32}.chromiumapp.org/"
    r = await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "4/fake-code", "state": state, "redirect_uri": redirect},
    )
    assert r.status_code == 400 and r.json()["reason"] == reason


async def test_reconnect_does_not_duplicate_user_or_account(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: Factory
):
    await sign_in(client)
    async with session_factory() as s, s.begin():
        await s.execute(text("UPDATE connected_accounts SET initial_sync_completed_at = now()"))
    await sign_in(client)
    assert await scalar(session_factory, "SELECT count(*) FROM users") == 1
    assert await scalar(session_factory, "SELECT count(*) FROM connected_accounts") == 1
    assert await scalar(session_factory, "SELECT count(*) FROM oauth_credentials") == 1
    assert await scalar(session_factory, "SELECT count(*) FROM jobs") == 1  # no second sync


async def test_callback_is_rate_limited(client: httpx.AsyncClient, google: FakeGoogle):
    body = {"code": "4/x", "state": "s" * 43, "redirect_uri": REDIRECT_URI}
    statuses = [
        (await client.post("/api/v1/auth/google/callback", json=body)).status_code
        for _ in range(11)
    ]
    assert statuses[:10] == [400] * 10
    assert statuses[10] == 429


# --- sessions --------------------------------------------------------------------------------


async def test_me_requires_valid_bearer_token(client: httpx.AsyncClient, google: FakeGoogle):
    tokens = await sign_in(client)
    ok = await client.get("/api/v1/me", headers=bearer(tokens["access_token"]))
    assert ok.status_code == 200
    assert ok.json()["email"] == "ada@example.com"
    for headers in ({}, bearer("rdr_at_invalid"), bearer(tokens["refresh_token"]), {"X": "y"}):
        r = await client.get("/api/v1/me", headers=headers)
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"


async def test_refresh_rotates_tokens_and_invalidates_old_ones(
    client: httpx.AsyncClient, google: FakeGoogle
):
    first = await sign_in(client)
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert r.status_code == 200
    second = r.json()
    assert second["access_token"] != first["access_token"]
    assert (
        await client.get("/api/v1/me", headers=bearer(first["access_token"]))
    ).status_code == 401
    assert (
        await client.get("/api/v1/me", headers=bearer(second["access_token"]))
    ).status_code == 200


async def test_session_lasts_a_year_and_each_refresh_extends_it(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: Factory
):
    first = await sign_in(client)
    days_left = "SELECT extract(epoch FROM max(expires_at) - now()) / 86400 FROM sessions"
    assert await scalar(session_factory, days_left) > 364
    # 11 months later the session is near its end; using it renews the full year.
    async with session_factory() as s, s.begin():
        await s.execute(text("UPDATE sessions SET expires_at = now() + interval '30 days'"))
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert r.status_code == 200
    assert await scalar(session_factory, days_left) > 364


async def test_refresh_token_reuse_revokes_the_whole_family(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: Factory
):
    first = await sign_in(client)
    second = (
        await client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    ).json()
    # An attacker replays the stolen first refresh token:
    stolen = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
    )
    assert stolen.status_code == 401
    # ...which also logs out the legitimate holder of the newer tokens.
    me = await client.get("/api/v1/me", headers=bearer(second["access_token"]))
    assert me.status_code == 401
    refreshed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]}
    )
    assert refreshed.status_code == 401
    assert (
        await scalar(
            session_factory,
            "SELECT count(*) FROM audit_logs WHERE event_type = 'auth.refresh_token_reuse'",
        )
        == 1
    )


async def test_logout_revokes_session(client: httpx.AsyncClient, google: FakeGoogle):
    tokens = await sign_in(client)
    r = await client.post("/api/v1/auth/logout", headers=bearer(tokens["access_token"]))
    assert r.status_code == 204
    assert (
        await client.get("/api/v1/me", headers=bearer(tokens["access_token"]))
    ).status_code == 401
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401


async def test_expired_access_token_rejected(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: Factory
):
    tokens = await sign_in(client)
    async with session_factory() as s, s.begin():
        await s.execute(text("UPDATE sessions SET access_expires_at = now() - interval '1 s'"))
    assert (
        await client.get("/api/v1/me", headers=bearer(tokens["access_token"]))
    ).status_code == 401


def test_google_settings_require_token_keys():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="RADAR_TOKEN_KEYS"):
        google_settings(token_keys=None)
