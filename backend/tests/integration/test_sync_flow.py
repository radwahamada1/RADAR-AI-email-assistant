"""End-to-end Gmail sync against fake Google + fake Gmail: connect → sync → read → disconnect."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.google_access import TOKEN_CACHE, AccessTokenCache, GoogleAccess
from app.workers.jobs.gmail import gmail_periodic_tasks, register_gmail_handlers
from app.workers.runner import HandlerRegistry, Worker
from tests.fakes.gmail import FakeGmail, install_fake_gmail, message
from tests.fakes.google import REDIRECT_URI, FakeGoogle, make_id_token
from tests.integration.conftest import google_settings

pytestmark = pytest.mark.integration

Factory = async_sessionmaker[AsyncSession]
BASE_MS = 1_790_000_000_000


@pytest.fixture
def gmail(google: FakeGoogle) -> FakeGmail:
    return install_fake_gmail(google.router)


@pytest.fixture
async def worker(session_factory: Factory) -> AsyncIterator[Worker]:
    TOKEN_CACHE._tokens.clear()
    settings = google_settings(sync_page_size=2, sync_max_messages=50)
    async with httpx.AsyncClient() as http:
        registry = HandlerRegistry()
        access = GoogleAccess(settings, http, _vault(settings), cache=AccessTokenCache())
        register_gmail_handlers(registry, settings, access)
        yield Worker(
            session_factory=session_factory,
            registry=registry,
            periodic=gmail_periodic_tasks(settings),
        )


def _vault(settings: Any) -> Any:
    from app.main import build_vault

    return build_vault(settings)


async def drain(worker: Worker, limit: int = 200) -> int:
    count = 0
    while await worker.run_once():
        count += 1
        assert count < limit, "job loop did not settle"
    return count


async def sign_in(client: httpx.AsyncClient) -> str:
    r = await client.post("/api/v1/auth/google/start", json={"redirect_uri": REDIRECT_URI})
    state = r.json()["state"]
    r = await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "4/c", "state": state, "redirect_uri": REDIRECT_URI},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["access_token"])


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def q(factory: Factory, sql: str, **params: Any) -> Any:
    async with factory() as s:
        return (await s.execute(text(sql), params)).scalar()


def seed(gmail: FakeGmail, n: int) -> None:
    for i in range(n):
        gmail.add(
            message(
                f"m{i}",
                thread_id="t-shared" if i < 2 else None,
                subject=f"Subject {i}",
                text=f"Body {i} " + "x" * 200 + f" private tail SECRET-TAIL-{i}",
                internal_ms=BASE_MS + i * 1000,
            ),
            record_history=False,
        )


async def test_initial_sync_stores_metadata_threads_and_cursor(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    seed(gmail, 5)
    token = await sign_in(client)
    await drain(worker)

    assert await q(session_factory, "SELECT count(*) FROM emails") == 5
    assert await q(session_factory, "SELECT count(*) FROM email_threads") == 4
    assert (
        await q(
            session_factory,
            "SELECT message_count FROM email_threads WHERE gmail_thread_id='t-shared'",
        )
        == 2
    )
    assert await q(session_factory, "SELECT sync_state FROM connected_accounts") == "idle"
    assert (
        await q(session_factory, "SELECT gmail_history_id FROM connected_accounts")
        == gmail.history_id
    )

    r = await client.get("/api/v1/accounts", headers=auth(token))
    account = r.json()["accounts"][0]
    assert account["email_count"] == 5 and account["sync_state"] == "idle"
    assert account["initial_sync_completed_at"] is not None


async def test_email_bodies_are_never_persisted(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    seed(gmail, 3)
    await sign_in(client)
    await drain(worker)
    leaked = await q(
        session_factory,
        "SELECT count(*) FROM emails e WHERE row_to_json(e)::text LIKE '%SECRET-TAIL%'",
    )
    assert leaked == 0  # only Gmail's short snippet is stored, never the body


async def test_rerunning_sync_creates_no_duplicates(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    seed(gmail, 4)
    token = await sign_in(client)
    await drain(worker)
    await client.post("/api/v1/sync", headers=auth(token))
    async with session_factory() as s, s.begin():  # force a full re-run of the initial sync
        await s.execute(text("UPDATE connected_accounts SET sync_state = 'pending'"))
    await client.post("/api/v1/sync", headers=auth(token))
    await drain(worker)
    assert await q(session_factory, "SELECT count(*) FROM emails") == 4
    assert await q(session_factory, "SELECT count(*) FROM email_threads") == 3


async def test_incremental_sync_applies_adds_deletes_and_label_changes(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    seed(gmail, 3)
    token = await sign_in(client)
    await drain(worker)

    gmail.add(message("new1", subject="Interview invitation", internal_ms=BASE_MS + 99_000))
    gmail.relabel("m1", remove=["UNREAD"])
    gmail.delete("m0")
    gmail.relabel("m2", add=["TRASH"])  # moved to trash → removed locally

    r = await client.post("/api/v1/sync", headers=auth(token))
    assert r.status_code == 202 and r.json()["queued"] == 1
    await drain(worker)

    ids = {
        row
        for row in (await _all(session_factory, "SELECT gmail_message_id FROM emails ORDER BY 1"))
    }
    assert ids == {"m1", "new1"}
    assert (
        await q(session_factory, "SELECT is_unread FROM emails WHERE gmail_message_id='m1'")
        is False
    )
    assert (
        await q(session_factory, "SELECT gmail_history_id FROM connected_accounts")
        == gmail.history_id
    )


async def test_expired_history_triggers_bounded_resync(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    seed(gmail, 3)
    token = await sign_in(client)
    await drain(worker)
    gmail.history_expired = True
    gmail.add(message("late", internal_ms=BASE_MS + 50_000), record_history=False)
    await client.post("/api/v1/sync", headers=auth(token))
    assert await worker.run_once()  # incremental sync hits the expired cursor
    assert await q(session_factory, "SELECT sync_state FROM connected_accounts") == "pending"
    gmail.history_expired = False  # the resync itself uses messages.list, not history
    await drain(worker)
    assert await q(session_factory, "SELECT count(*) FROM emails") == 4
    assert await q(session_factory, "SELECT sync_state FROM connected_accounts") == "idle"


async def test_initial_sync_respects_message_cap(
    client: httpx.AsyncClient, gmail: FakeGmail, session_factory: Factory
):
    TOKEN_CACHE._tokens.clear()
    settings = google_settings(sync_page_size=4, sync_max_messages=10)
    seed(gmail, 12)
    await sign_in(client)
    async with httpx.AsyncClient() as http:
        registry = HandlerRegistry()
        register_gmail_handlers(registry, settings, GoogleAccess(settings, http, _vault(settings)))
        await drain(Worker(session_factory=session_factory, registry=registry))
    assert await q(session_factory, "SELECT count(*) FROM emails") == 10


async def test_revoked_google_grant_pauses_account_without_retry_storm(
    client: httpx.AsyncClient,
    gmail: FakeGmail,
    google: FakeGoogle,
    worker: Worker,
    session_factory: Factory,
):
    seed(gmail, 2)
    token = await sign_in(client)
    google.refresh_error = (400, {"error": "invalid_grant"})
    await drain(worker)
    assert await q(session_factory, "SELECT status FROM connected_accounts") == "reauth_required"
    assert await q(session_factory, "SELECT count(*) FROM jobs WHERE status = 'queued'") == 0
    assert await q(session_factory, "SELECT count(*) FROM emails") == 0
    account = (await client.get("/api/v1/accounts", headers=auth(token))).json()["accounts"][0]
    assert account["status"] == "reauth_required"
    assert "Reconnect" in account["last_sync_error"]

    # Reconnecting reactivates the account and sync resumes.
    google.refresh_error = None
    await sign_in(client)
    await drain(worker)
    assert await q(session_factory, "SELECT status FROM connected_accounts") == "active"
    assert await q(session_factory, "SELECT count(*) FROM emails") == 2


async def test_transient_gmail_errors_are_retried_transparently(
    client: httpx.AsyncClient, gmail: FakeGmail, session_factory: Factory
):
    TOKEN_CACHE._tokens.clear()
    settings = google_settings(sync_page_size=10)
    seed(gmail, 2)
    await sign_in(client)
    gmail.fail_next = [503, 429]

    async def no_sleep(_: float) -> None:
        return None

    async with httpx.AsyncClient() as http:
        access = GoogleAccess(settings, http, _vault(settings), cache=AccessTokenCache())
        original = access.gmail

        def gmail_no_sleep(session: Any, account_id: Any) -> Any:
            client_ = original(session, account_id)
            client_._sleep = no_sleep  # keep the test fast; backoff timing is unit-tested
            return client_

        access.gmail = gmail_no_sleep  # type: ignore[method-assign]
        registry = HandlerRegistry()
        register_gmail_handlers(registry, settings, access)
        await drain(Worker(session_factory=session_factory, registry=registry))
    assert await q(session_factory, "SELECT count(*) FROM emails") == 2


async def test_disconnect_revokes_deletes_credential_and_purges_data(
    client: httpx.AsyncClient,
    gmail: FakeGmail,
    google: FakeGoogle,
    worker: Worker,
    session_factory: Factory,
):
    seed(gmail, 3)
    token = await sign_in(client)
    await drain(worker)
    account_id = (await client.get("/api/v1/accounts", headers=auth(token))).json()["accounts"][0][
        "id"
    ]

    r = await client.delete(f"/api/v1/accounts/{account_id}", headers=auth(token))
    assert r.status_code == 202
    assert r.json() == {"google_revoked": True, "data_purge": "scheduled"}
    assert google.revoked == ["1//fake-refresh-token-abcdefghij"]
    assert await q(session_factory, "SELECT count(*) FROM oauth_credentials") == 0

    await drain(worker)
    assert await q(session_factory, "SELECT count(*) FROM emails") == 0
    assert await q(session_factory, "SELECT count(*) FROM email_threads") == 0
    assert (await client.get("/api/v1/accounts", headers=auth(token))).json()["accounts"] == []
    assert (
        await q(
            session_factory,
            "SELECT count(*) FROM audit_logs WHERE event_type='account.disconnected'",
        )
        == 1
    )
    # Periodic scheduling ignores disconnected accounts.
    await worker.run_periodic(now=10**9)
    assert await q(session_factory, "SELECT count(*) FROM jobs WHERE status='queued'") == 0


async def test_emails_api_lists_pages_and_fetches_body_live(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker
):
    seed(gmail, 5)
    token = await sign_in(client)
    await drain(worker)

    first = (await client.get("/api/v1/emails?limit=2", headers=auth(token))).json()
    assert [e["subject"] for e in first["items"]] == ["Subject 4", "Subject 3"]
    second = (
        await client.get(
            f"/api/v1/emails?limit=2&cursor={first['next_cursor']}", headers=auth(token)
        )
    ).json()
    assert [e["subject"] for e in second["items"]] == ["Subject 2", "Subject 1"]
    last = (
        await client.get(
            f"/api/v1/emails?limit=2&cursor={second['next_cursor']}", headers=auth(token)
        )
    ).json()
    assert [e["subject"] for e in last["items"]] == ["Subject 0"] and last["next_cursor"] is None

    email_id = first["items"][0]["id"]
    detail = (await client.get(f"/api/v1/emails/{email_id}", headers=auth(token))).json()
    assert "SECRET-TAIL-4" in detail["body_text"]  # fetched live from Gmail
    assert detail["to"] == [{"name": "Ada Example", "address": "ada@example.com"}]

    thread_id = (await client.get("/api/v1/emails?limit=10", headers=auth(token))).json()["items"][
        -1
    ]["thread_id"]
    thread = (await client.get(f"/api/v1/threads/{thread_id}", headers=auth(token))).json()
    assert thread["message_count"] == 2
    assert [e["subject"] for e in thread["emails"]] == ["Subject 0", "Subject 1"]

    assert (
        await client.get("/api/v1/emails?cursor=@@bad@@", headers=auth(token))
    ).status_code == 400


async def test_users_cannot_access_each_others_data(
    client: httpx.AsyncClient, gmail: FakeGmail, google: FakeGoogle, worker: Worker
):
    seed(gmail, 2)
    alice = await sign_in(client)
    await drain(worker)
    alice_email = (await client.get("/api/v1/emails", headers=auth(alice))).json()["items"][0]
    alice_account = (await client.get("/api/v1/accounts", headers=auth(alice))).json()["accounts"][
        0
    ]

    google.id_token_overrides = {"sub": "2000000000002", "email": "bob@example.com", "name": "Bob"}
    bob = await sign_in(client)

    assert (await client.get("/api/v1/emails", headers=auth(bob))).json()["items"] == []
    for path in (
        f"/api/v1/emails/{alice_email['id']}",
        f"/api/v1/threads/{alice_email['thread_id']}",
    ):
        r = await client.get(path, headers=auth(bob))
        assert r.status_code == 404, path
    r = await client.delete(f"/api/v1/accounts/{alice_account['id']}", headers=auth(bob))
    assert r.status_code == 404
    accounts = (await client.get("/api/v1/accounts", headers=auth(bob))).json()["accounts"]
    assert [a["email"] for a in accounts] == ["bob@example.com"]


async def test_mail_endpoints_require_authentication(client: httpx.AsyncClient):
    for method, path in (
        ("GET", "/api/v1/accounts"),
        ("GET", "/api/v1/emails"),
        ("POST", "/api/v1/sync"),
        ("DELETE", "/api/v1/accounts/00000000-0000-0000-0000-000000000000"),
    ):
        r = await client.request(method, path)
        assert r.status_code == 401, path


async def _all(factory: Factory, sql: str) -> list[Any]:
    async with factory() as s:
        return list((await s.execute(text(sql))).scalars())


_ = make_id_token  # imported for readers; used via FakeGoogle overrides


async def test_periodic_scheduling_enqueues_once_per_interval(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    seed(gmail, 1)
    await sign_in(client)
    await drain(worker)
    await worker.run_periodic(now=10**9)
    worker._next_run.clear()
    await worker.run_periodic(now=10**9)  # same time bucket → deduplicated by idempotency key
    queued = await q(
        session_factory, "SELECT count(*) FROM jobs WHERE status='queued' AND kind='gmail.sync'"
    )
    assert queued == 1


async def test_email_detail_with_revoked_grant_flags_account(
    client: httpx.AsyncClient,
    gmail: FakeGmail,
    google: FakeGoogle,
    worker: Worker,
    session_factory: Factory,
):
    """D2: a 401-after-refresh while opening an email marks the account reauth_required."""
    from app.services.google_access import TOKEN_CACHE

    seed(gmail, 1)
    token = await sign_in(client)
    await drain(worker)
    email_id = await q(session_factory, "SELECT id::text FROM emails LIMIT 1")
    TOKEN_CACHE._tokens.clear()
    google.refresh_error = (400, {"error": "invalid_grant"})
    r = await client.get(f"/api/v1/emails/{email_id}", headers=auth(token))
    assert r.status_code == 409 and r.json()["code"] == "reauth_required"
    assert await q(session_factory, "SELECT status FROM connected_accounts") == "reauth_required"
