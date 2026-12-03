"""D1 regression: concurrent callers share one Google token refresh."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.main import build_vault
from app.services.google_access import AccessTokenCache, AccountReauthRequired, GoogleAccess
from tests.fakes.google import FakeGoogle
from tests.integration.conftest import google_settings
from tests.integration.test_sync_flow import sign_in

pytestmark = pytest.mark.integration


def refreshes(google: FakeGoogle) -> int:
    return sum(1 for f in google.token_requests if f["grant_type"] == ["refresh_token"])


async def setup(client: httpx.AsyncClient, session_factory: async_sessionmaker[AsyncSession]):
    await sign_in(client)
    async with session_factory() as s:
        return (await s.execute(text("SELECT id FROM connected_accounts"))).scalar_one()


async def test_concurrent_requests_trigger_one_refresh(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: async_sessionmaker[AsyncSession]
):
    account_id = await setup(client, session_factory)
    settings = google_settings()
    async with httpx.AsyncClient() as http, session_factory() as session:
        access = GoogleAccess(settings, http, build_vault(settings), cache=AccessTokenCache())
        tokens = await asyncio.gather(
            *(access.access_token(session, account_id) for _ in range(20))
        )
    assert len(set(tokens)) == 1
    assert refreshes(google) == 1


async def test_many_401s_for_the_same_token_refresh_once(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: async_sessionmaker[AsyncSession]
):
    account_id = await setup(client, session_factory)
    settings = google_settings()
    async with httpx.AsyncClient() as http, session_factory() as session:
        access = GoogleAccess(settings, http, build_vault(settings), cache=AccessTokenCache())
        first = await access.access_token(session, account_id)
        renewed = await asyncio.gather(
            *(access.access_token(session, account_id, rejected=first) for _ in range(50))
        )
    assert len(set(renewed)) == 1 and renewed[0] != first
    assert refreshes(google) == 2  # the initial one + exactly one after the 401s


async def test_failed_refresh_does_not_block_later_attempts(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: async_sessionmaker[AsyncSession]
):
    account_id = await setup(client, session_factory)
    settings = google_settings()
    async with httpx.AsyncClient() as http, session_factory() as session:
        access = GoogleAccess(settings, http, build_vault(settings), cache=AccessTokenCache())
        google.refresh_error = (400, {"error": "invalid_grant"})
        with pytest.raises(AccountReauthRequired):
            await access.access_token(session, account_id)
        google.refresh_error = None
        assert (await access.access_token(session, account_id)).startswith("ya29.")
