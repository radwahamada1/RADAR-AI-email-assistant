"""Gmail client retry, quota and auth behaviour against a fake Gmail (respx)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from app.integrations.gmail.client import (
    GmailAuthError,
    GmailClient,
    GmailError,
    HistoryExpiredError,
)
from tests.fakes.gmail import FakeGmail, install_fake_gmail, message
from tests.fakes.google import GMAIL_BASE


class Tokens:
    def __init__(self) -> None:
        self.refreshes = 0
        self.token = "ya29.first"

    async def __call__(self, rejected: str | None) -> str:
        if rejected is not None and rejected == self.token:
            self.refreshes += 1
            self.token = f"ya29.refreshed-{self.refreshes}"
        return self.token


@pytest.fixture
async def setup() -> AsyncIterator[tuple[GmailClient, FakeGmail, Tokens, list[float]]]:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    with respx.mock(assert_all_called=False) as router:
        gmail = install_fake_gmail(router)
        tokens = Tokens()
        async with httpx.AsyncClient() as http:
            yield (
                GmailClient(http, tokens, base_url=GMAIL_BASE, sleep=fake_sleep, max_retries=3),
                gmail,
                tokens,
                sleeps,
            )


async def test_lists_messages_with_pagination(setup):
    client, gmail, _, _ = setup
    for i in range(5):
        gmail.add(message(f"m{i}", internal_ms=1_790_000_000_000 + i))
    ids, token = await client.list_message_ids(query="newer_than:30d")
    assert ids == ["m4", "m3"] and token == "2"
    ids, token = await client.list_message_ids(query="newer_than:30d", page_token=token)
    assert ids == ["m2", "m1"]


async def test_retries_rate_limits_and_server_errors_with_backoff(setup):
    client, gmail, _, sleeps = setup
    gmail.fail_next = [429, 403, 503]
    profile = await client.get_profile()
    assert profile["emailAddress"] == "ada@example.com"
    assert len(sleeps) == 3
    assert sleeps[0] < sleeps[1] < sleeps[2]  # exponential


async def test_gives_up_after_max_retries(setup):
    client, gmail, _, sleeps = setup
    gmail.fail_next = [503] * 10
    with pytest.raises(GmailError) as info:
        await client.get_profile()
    assert info.value.status == 503
    assert len(sleeps) == 3


async def test_non_retryable_403_fails_fast():
    with respx.mock() as router:
        router.get(f"{GMAIL_BASE}/users/me/profile").respond(
            403, json={"error": {"errors": [{"reason": "insufficientPermissions"}]}}
        )
        async with httpx.AsyncClient() as http:
            client = GmailClient(http, Tokens(), base_url=GMAIL_BASE)
            with pytest.raises(GmailError) as info:
                await client.get_profile()
    assert info.value.reason == "insufficientPermissions"


async def test_honours_retry_after_header():
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    with respx.mock() as router:
        route = router.get(f"{GMAIL_BASE}/users/me/profile")
        route.side_effect = [
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, json={"historyId": "5"}),
        ]
        async with httpx.AsyncClient() as http:
            client = GmailClient(http, Tokens(), base_url=GMAIL_BASE, sleep=fake_sleep)
            await client.get_profile()
    assert sleeps == [7.0]


async def test_refreshes_token_once_on_401():
    tokens = Tokens()
    with respx.mock() as router:
        route = router.get(f"{GMAIL_BASE}/users/me/profile")
        route.side_effect = [httpx.Response(401), httpx.Response(200, json={"historyId": "5"})]
        async with httpx.AsyncClient() as http:
            await GmailClient(http, tokens, base_url=GMAIL_BASE).get_profile()
        assert route.calls[1].request.headers["authorization"] == "Bearer ya29.refreshed-1"
    assert tokens.refreshes == 1


async def test_persistent_401_raises_auth_error():
    with respx.mock() as router:
        router.get(f"{GMAIL_BASE}/users/me/profile").respond(401)
        async with httpx.AsyncClient() as http:
            with pytest.raises(GmailAuthError):
                await GmailClient(http, Tokens(), base_url=GMAIL_BASE).get_profile()


async def test_expired_history_raises_history_expired(setup):
    client, gmail, _, _ = setup
    gmail.history_expired = True
    with pytest.raises(HistoryExpiredError):
        await client.list_history(start_history_id=1)


async def test_network_errors_are_retried():
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    with respx.mock() as router:
        route = router.get(f"{GMAIL_BASE}/users/me/profile")
        route.side_effect = [
            httpx.ConnectError("boom"),
            httpx.Response(200, json={"historyId": "9"}),
        ]
        async with httpx.AsyncClient() as http:
            client = GmailClient(http, Tokens(), base_url=GMAIL_BASE, sleep=fake_sleep)
            assert (await client.get_profile())["historyId"] == "9"
    assert len(sleeps) == 1
