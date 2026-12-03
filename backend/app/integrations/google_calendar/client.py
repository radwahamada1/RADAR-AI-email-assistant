"""Minimal Google Calendar client (calendar.events scope): list and create events."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.integrations.gmail.client import GmailAuthError, GmailError, TokenProvider

CALENDAR_BASE = "https://www.googleapis.com/calendar/v3"


class CalendarClient:
    def __init__(
        self, http: httpx.AsyncClient, token_provider: TokenProvider, base_url: str = CALENDAR_BASE
    ) -> None:
        self._http = http
        self._tokens = token_provider
        self._base = base_url.rstrip("/")

    async def _call(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        token = await self._tokens(None)
        for attempt in range(2):
            try:
                response = await self._http.request(
                    method,
                    f"{self._base}{path}",
                    params=params,
                    json=json_body,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                raise GmailError(0, "calendar_network") from exc
            if response.status_code == 401 and attempt == 0:
                token = await self._tokens(token)
                continue
            if response.status_code == 401:
                raise GmailAuthError(401)
            if response.status_code >= 400:
                raise GmailError(response.status_code, "calendar")
            data = response.json() if response.content else {}
            return data if isinstance(data, dict) else {}
        raise GmailError(0, "calendar")  # pragma: no cover

    async def list_events(
        self, time_min: datetime, time_max: datetime, limit: int = 20
    ) -> list[dict[str, Any]]:
        data = await self._call(
            "GET",
            "/calendars/primary/events",
            params={
                "timeMin": time_min.isoformat(),
                "timeMax": time_max.isoformat(),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": limit,
            },
        )
        return list(data.get("items") or [])

    async def create_event(
        self, event: dict[str, Any], *, notify_attendees: bool
    ) -> dict[str, Any]:
        return await self._call(
            "POST",
            "/calendars/primary/events",
            params={"sendUpdates": "all" if notify_attendees else "none"},
            json_body=event,
        )

    async def get_event(self, event_id: str) -> dict[str, Any]:
        return await self._call("GET", f"/calendars/primary/events/{event_id}")
