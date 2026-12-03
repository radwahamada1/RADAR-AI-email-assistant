"""Short-lived Google access tokens and Gmail clients for a connected account.

Access tokens are minted from the encrypted refresh token on demand and cached in process
memory only (never persisted, never logged). If Google rejects the refresh token
(``invalid_grant``: revoked, expired, or 7-day Testing-mode expiry), the account is flagged
``reauth_required`` and sync pauses until the user reconnects.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.integrations.gmail.client import GmailClient
from app.integrations.google_calendar.client import CalendarClient
from app.integrations.google_oauth.client import GoogleOAuthClient, InvalidGrantError
from app.repositories import account_repository as accounts
from app.security.vault import Vault
from app.services.auth_service import credential_context

_EXPIRY_MARGIN_S = 60


class AccountReauthRequired(Exception):
    def __init__(self, account_id: uuid.UUID) -> None:
        super().__init__(f"account {account_id} requires re-authorization")
        self.account_id = account_id


@dataclass
class AccessTokenCache:
    _tokens: dict[uuid.UUID, tuple[str, float]] = field(default_factory=dict)
    _locks: dict[uuid.UUID, asyncio.Lock] = field(default_factory=dict)

    def lock(self, account_id: uuid.UUID) -> asyncio.Lock:
        """One refresh at a time per account (single-flight), per process."""
        return self._locks.setdefault(account_id, asyncio.Lock())

    def get(self, account_id: uuid.UUID) -> str | None:
        entry = self._tokens.get(account_id)
        if entry and entry[1] > time.monotonic():
            return entry[0]
        return None

    def put(self, account_id: uuid.UUID, token: str, expires_in: int) -> None:
        self._tokens[account_id] = (token, time.monotonic() + max(0, expires_in - _EXPIRY_MARGIN_S))

    def drop(self, account_id: uuid.UUID) -> None:
        self._tokens.pop(account_id, None)


# One cache per process (API or worker).
TOKEN_CACHE = AccessTokenCache()


@dataclass
class GoogleAccess:
    settings: Settings
    http: httpx.AsyncClient
    vault: Vault
    cache: AccessTokenCache = field(default_factory=lambda: TOKEN_CACHE)

    def oauth(self) -> GoogleOAuthClient:
        return GoogleOAuthClient(self.settings, self.http)

    async def refresh_token(self, session: AsyncSession, account_id: uuid.UUID) -> str:
        sealed = await accounts.get_credential(session, account_id)
        if sealed is None:
            raise AccountReauthRequired(account_id)
        return self.vault.open(sealed, context=credential_context(account_id))

    async def access_token(
        self, session: AsyncSession, account_id: uuid.UUID, *, rejected: str | None = None
    ) -> str:
        """A valid access token. ``rejected`` is a token Gmail just answered 401 for.

        Concurrent callers share one refresh: the first refreshes while the others wait, then
        reuse the new token. After a 401, a refresh happens only if the rejected token is still
        the cached one (another caller may already have replaced it).
        """
        cached = self.cache.get(account_id)
        if cached and cached != rejected:
            return cached
        async with self.cache.lock(account_id):
            cached = self.cache.get(account_id)
            if cached and cached != rejected:
                return cached  # refreshed by another caller while we waited
            if rejected is not None:
                self.cache.drop(account_id)
            refresh = await self.refresh_token(session, account_id)
            try:
                grant = await self.oauth().refresh(refresh)
            except InvalidGrantError as exc:
                self.cache.drop(account_id)
                raise AccountReauthRequired(account_id) from exc
            self.cache.put(account_id, grant.access_token, grant.expires_in)
            return grant.access_token

    def gmail(self, session: AsyncSession, account_id: uuid.UUID) -> GmailClient:
        async def provider(rejected: str | None) -> str:
            return await self.access_token(session, account_id, rejected=rejected)

        return GmailClient(
            self.http,
            provider,
            base_url=self.settings.gmail_api_base,
            max_concurrency=self.settings.gmail_max_concurrency,
        )

    def calendar(self, session: AsyncSession, account_id: uuid.UUID) -> CalendarClient:
        async def provider(rejected: str | None) -> str:
            return await self.access_token(session, account_id, rejected=rejected)

        return CalendarClient(self.http, provider, base_url=self.settings.calendar_api_base)
