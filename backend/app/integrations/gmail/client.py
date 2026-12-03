"""Async Gmail REST client.

Retries with exponential backoff + jitter on rate limits and transient errors, honours
Retry-After, refreshes the access token once on 401, and caps concurrency per client so one
account's sync cannot exhaust its per-user quota. Sync uses ``gmail.readonly``; drafts need
``gmail.compose``; label changes and Trash need ``gmail.modify``. There is deliberately no
permanent-delete method.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx

TokenProvider = Callable[[str | None], Awaitable[str]]  # rejected token (or None) -> token

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_RETRYABLE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError"}


class GmailError(Exception):
    def __init__(self, status: int, reason: str | None = None) -> None:
        super().__init__(f"gmail api error {status} {reason or ''}".strip())
        self.status = status
        self.reason = reason


class GmailAuthError(GmailError):
    """Access token rejected even after refresh."""


class GmailNotFoundError(GmailError):
    pass


class HistoryExpiredError(GmailError):
    """startHistoryId is too old (or invalid): a full resync is required."""


def _reason(response: httpx.Response) -> str | None:
    try:
        errors = response.json().get("error", {}).get("errors", [])
        return str(errors[0].get("reason")) if errors else None
    except (ValueError, AttributeError, IndexError):
        return None


class GmailClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        token_provider: TokenProvider,
        *,
        base_url: str = "https://gmail.googleapis.com/gmail/v1",
        max_retries: int = 5,
        max_concurrency: int = 5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self._http = http
        self._token_provider = token_provider
        self._base = base_url.rstrip("/") + "/users/me"
        self._max_retries = max_retries
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._sleep = sleep
        self._rng = rng or random.Random()  # noqa: S311 — jitter only

    async def _request(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        method: str = "GET",
        json_body: dict[str, Any] | None = None,
        idempotent: bool | None = None,
    ) -> dict[str, Any]:
        # Label changes, trash and untrash converge to the same state when repeated, so they
        # may be retried like reads; creating a draft may not.
        safe_to_retry = method == "GET" if idempotent is None else idempotent
        refreshed = False
        attempt = 0
        while True:
            token = await self._token_provider(None)
            async with self._semaphore:
                try:
                    response = await self._http.request(
                        method,
                        f"{self._base}{path}",
                        params=params,
                        json=json_body,
                        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    )
                except (httpx.TimeoutException, httpx.TransportError):
                    response = None
            if response is not None and response.status_code == 204:
                return {}  # e.g. messages.batchModify: success without a body
            if response is not None and response.status_code in (200, 201):
                data = response.json()
                return data if isinstance(data, dict) else {}

            if response is not None and response.status_code == 401:
                if refreshed:
                    raise GmailAuthError(401)
                await self._token_provider(token)  # refresh only if still the cached token
                refreshed = True
                continue
            if response is not None and response.status_code == 404:
                raise GmailNotFoundError(404, _reason(response))

            retryable = response is None or response.status_code in _RETRYABLE_STATUS
            if not safe_to_retry and (response is None or response.status_code != 429):
                retryable = False  # a non-idempotent call may have succeeded: never repeat it
            reason = _reason(response) if response is not None else "network"
            if response is not None and response.status_code == 403:
                retryable = reason in _RETRYABLE_REASONS
            if not retryable or attempt >= self._max_retries:
                raise GmailError(response.status_code if response is not None else 0, reason)
            await self._sleep(self._delay(attempt, response))
            attempt += 1

    def _delay(self, attempt: int, response: httpx.Response | None) -> float:
        if response is not None:
            retry_after = response.headers.get("retry-after", "")
            if retry_after.isdigit():
                return min(float(retry_after), 120.0)
        return min(32.0, 2.0**attempt) + self._rng.uniform(0, 1)

    # --- API operations -----------------------------------------------------------------

    async def get_profile(self) -> dict[str, Any]:
        return await self._request("/profile")

    async def list_message_ids(
        self, *, query: str, page_token: str | None = None, max_results: int = 100
    ) -> tuple[list[str], str | None]:
        params: dict[str, Any] = {
            "q": query,
            "maxResults": max_results,
            "includeSpamTrash": "false",
        }
        if page_token:
            params["pageToken"] = page_token
        data = await self._request("/messages", params)
        ids = [str(m["id"]) for m in data.get("messages") or [] if "id" in m]
        token = data.get("nextPageToken")
        return ids, str(token) if token else None

    async def get_message(self, message_id: str, *, fmt: str = "full") -> dict[str, Any]:
        return await self._request(f"/messages/{message_id}", {"format": fmt})

    async def list_history(
        self,
        *,
        start_history_id: int,
        page_token: str | None = None,
        history_types: Sequence[str] = (
            "messageAdded",
            "messageDeleted",
            "labelAdded",
            "labelRemoved",
        ),
        max_results: int = 500,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "startHistoryId": start_history_id,
            "historyTypes": list(history_types),
            "maxResults": max_results,
        }
        if page_token:
            params["pageToken"] = page_token
        try:
            return await self._request("/history", params)
        except GmailNotFoundError as exc:
            raise HistoryExpiredError(404, exc.reason) from exc

    async def create_draft(self, raw_rfc822: bytes, thread_id: str | None) -> dict[str, Any]:
        """Create a Gmail DRAFT (requires gmail.compose). Nothing is sent."""
        import base64

        message: dict[str, Any] = {"raw": base64.urlsafe_b64encode(raw_rfc822).decode()}
        if thread_id:
            message["threadId"] = thread_id
        return await self._request("/drafts", method="POST", json_body={"message": message})

    async def get_draft(self, draft_id: str) -> dict[str, Any]:
        return await self._request(f"/drafts/{draft_id}", {"format": "minimal"})

    # --- inbox management (requires gmail.modify; never permanent deletion) -------------------

    async def batch_modify(
        self, message_ids: Sequence[str], *, add: Sequence[str] = (), remove: Sequence[str] = ()
    ) -> None:
        """Add/remove labels on up to 1000 messages (UNREAD, IMPORTANT, INBOX, user labels)."""
        ids = list(message_ids)
        for start in range(0, len(ids), 1000):
            await self._request(
                "/messages/batchModify",
                method="POST",
                json_body={
                    "ids": ids[start : start + 1000],
                    "addLabelIds": list(add),
                    "removeLabelIds": list(remove),
                },
                idempotent=True,
            )

    async def trash(self, message_id: str) -> dict[str, Any]:
        """Move to Gmail's Trash (recoverable for ~30 days). Never ``messages.delete``."""
        return await self._request(f"/messages/{message_id}/trash", method="POST", idempotent=True)

    async def untrash(self, message_id: str) -> dict[str, Any]:
        return await self._request(
            f"/messages/{message_id}/untrash", method="POST", idempotent=True
        )

    async def list_labels(self) -> list[dict[str, Any]]:
        data = await self._request("/labels")
        return [label for label in data.get("labels") or [] if isinstance(label, dict)]

    async def create_label(self, name: str) -> dict[str, Any]:
        return await self._request(
            "/labels",
            method="POST",
            json_body={
                "name": name,
                "labelListVisibility": "labelShow",
                "messageListVisibility": "show",
            },
        )
