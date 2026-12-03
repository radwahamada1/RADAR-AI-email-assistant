"""A fake Google OAuth + Gmail backend for tests, built on respx.

Only synthetic data is used: fictional people, ``example.com``/``.test`` domains.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

import httpx
import respx

from app.integrations.google_oauth.client import GMAIL_READONLY

CLIENT_ID = "test-client-id.apps.googleusercontent.com"
CLIENT_SECRET = "test-client-secret"
REDIRECT_URI = f"https://{'a' * 32}.chromiumapp.org/"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_id_token(**overrides: Any) -> str:
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "1000000000001",
        "email": "ada@example.com",
        "email_verified": True,
        "name": "Ada Example",
        "exp": int(time.time()) + 3600,
    }
    claims.update(overrides)
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    return f"{header}.{b64url(json.dumps(claims).encode())}.{b64url(b'fake-signature')}"


@dataclass
class FakeGoogle:
    router: respx.MockRouter
    scope: str = f"openid email profile {GMAIL_READONLY}"
    id_token_overrides: dict[str, Any] = field(default_factory=dict)
    refresh_token: str | None = "1//fake-refresh-token-abcdefghij"
    exchange_error: tuple[int, dict[str, Any]] | None = None
    exchange_exception: Exception | None = None  # e.g. a TLS failure reaching the token endpoint
    refresh_error: tuple[int, dict[str, Any]] | None = None
    token_requests: list[dict[str, list[str]]] = field(default_factory=list)
    revoked: list[str] = field(default_factory=list)
    access_tokens_issued: int = 0

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        self.token_requests.append(form)
        grant = form["grant_type"][0]
        if grant == "authorization_code":
            if self.exchange_exception:
                raise self.exchange_exception
            if self.exchange_error:
                return httpx.Response(self.exchange_error[0], json=self.exchange_error[1])
            self.access_tokens_issued += 1
            body: dict[str, Any] = {
                "access_token": f"ya29.fake-access-{self.access_tokens_issued}",
                "expires_in": 3599,
                "scope": self.scope,
                "token_type": "Bearer",
                "id_token": make_id_token(**self.id_token_overrides),
            }
            if self.refresh_token:
                body["refresh_token"] = self.refresh_token
            return httpx.Response(200, json=body)
        if grant == "refresh_token":
            if self.refresh_error:
                return httpx.Response(self.refresh_error[0], json=self.refresh_error[1])
            self.access_tokens_issued += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"ya29.fake-access-{self.access_tokens_issued}",
                    "expires_in": 3599,
                    "scope": self.scope,
                    "token_type": "Bearer",
                },
            )
        return httpx.Response(400, json={"error": "unsupported_grant_type"})

    def _revoke(self, request: httpx.Request) -> httpx.Response:
        self.revoked.append(parse_qs(request.content.decode())["token"][0])
        return httpx.Response(200)


@contextmanager
def fake_google() -> Iterator[FakeGoogle]:
    with respx.mock(assert_all_called=False) as router:
        fake = FakeGoogle(router=router)
        router.post(TOKEN_URL).mock(side_effect=fake._token)
        router.post(REVOKE_URL).mock(side_effect=fake._revoke)
        yield fake
