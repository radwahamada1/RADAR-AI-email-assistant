"""Google OAuth 2.0 / OpenID Connect client (authorization-code flow with PKCE).

RADAR is a confidential client: the code is exchanged server-side with the client secret *and*
the PKCE verifier. Token endpoints are called with httpx directly (small surface, async, easy
to mock); no Google SDK is needed.
"""

from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import Settings

OPENID_SCOPES = ("openid", "email", "profile")
GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_COMPOSE = "https://www.googleapis.com/auth/gmail.compose"  # create drafts (never send)
CALENDAR_EVENTS = "https://www.googleapis.com/auth/calendar.events"
# Labels, read state, archive and Trash (recoverable). It does NOT allow permanent deletion
# (that needs the full https://mail.google.com/ scope, which RADAR never requests).
GMAIL_MODIFY = "https://www.googleapis.com/auth/gmail.modify"

# Scope profiles requested incrementally (docs/SECURITY.md §3.1). "assistant" adds the scopes the
# agent's approved actions need; "manage" adds inbox actions (bulk actions, cleanup). Each is
# requested only when the user enables it, and include_granted_scopes keeps earlier grants. The
# user may untick them on Google's screen: those features then stay unavailable, read-only RADAR
# keeps working.
SCOPE_PROFILES: dict[str, tuple[str, ...]] = {
    "base": (*OPENID_SCOPES, GMAIL_READONLY),
    "assistant": (*OPENID_SCOPES, GMAIL_READONLY, GMAIL_COMPOSE, CALENDAR_EVENTS),
    "manage": (*OPENID_SCOPES, GMAIL_READONLY, GMAIL_MODIFY),
}
REQUIRED_SCOPES: dict[str, frozenset[str]] = {
    "base": frozenset({GMAIL_READONLY}),
    "assistant": frozenset({GMAIL_READONLY}),
    "manage": frozenset({GMAIL_READONLY}),
}

_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
_CLOCK_SKEW_S = 120


_SAFE_REASON = re.compile(r"[a-z0-9_]{1,64}")


class GoogleOAuthError(Exception):
    """``code`` is RADAR's category; ``reason`` is a short, non-secret diagnostic such as Google's
    OAuth error code (``invalid_client``, ``redirect_uri_mismatch``) or the transport failure
    (``tls_certificate_verify_failed``). Neither ever contains a code, token or secret."""

    def __init__(self, code: str, message: str | None = None, *, reason: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code
        self.reason = reason if reason and _SAFE_REASON.fullmatch(reason) else None


def _transport_reason(exc: httpx.HTTPError) -> str:
    text = str(exc).upper()
    if "CERTIFICATE_VERIFY_FAILED" in text or "SSL" in text:
        return "tls_certificate_verify_failed"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.ProxyError):
        return "proxy_error"
    return "network_error"


class InvalidGrantError(GoogleOAuthError):
    """The refresh token or code is no longer valid (revoked, expired, already used)."""

    def __init__(self) -> None:
        super().__init__("invalid_grant")


@dataclass(frozen=True, slots=True)
class IdentityClaims:
    sub: str
    email: str
    name: str | None


@dataclass(frozen=True, slots=True)
class TokenGrant:
    access_token: str
    expires_in: int
    refresh_token: str | None
    scopes: frozenset[str]
    identity: IdentityClaims | None


def parse_id_token(id_token: str, client_id: str, now: float | None = None) -> IdentityClaims:
    """Validate the claims of an ID token received directly from Google's token endpoint.

    The signature is not verified: per OpenID Connect Core §3.1.3.7, a token obtained directly
    from the token endpoint over TLS may be trusted on the basis of that TLS connection. Claims
    (issuer, audience, expiry, verified email) are still checked.
    """
    try:
        _, payload_b64, _ = id_token.split(".")
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise GoogleOAuthError("invalid_id_token") from exc
    if not isinstance(payload, dict):
        raise GoogleOAuthError("invalid_id_token")
    now = time.time() if now is None else now
    aud = payload.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if payload.get("iss") not in _ISSUERS or client_id not in audiences:
        raise GoogleOAuthError(
            "invalid_id_token", "issuer or audience mismatch", reason="id_token_audience"
        )
    if not isinstance(payload.get("exp"), int | float) or payload["exp"] < now - _CLOCK_SKEW_S:
        # A token that Google just issued looks expired when this computer's clock is wrong.
        raise GoogleOAuthError("invalid_id_token", "expired", reason="id_token_expired_check_clock")
    sub, email = payload.get("sub"), payload.get("email")
    if not isinstance(sub, str) or not sub or not isinstance(email, str) or not email:
        raise GoogleOAuthError("invalid_id_token", "missing sub or email", reason="id_token_claims")
    if payload.get("email_verified") is not True:
        raise GoogleOAuthError("email_not_verified")
    name = payload.get("name")
    return IdentityClaims(sub=sub, email=email, name=name if isinstance(name, str) else None)


class GoogleOAuthClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        if not settings.google_configured:
            raise GoogleOAuthError("google_not_configured")
        assert settings.google_client_id and settings.google_client_secret
        self._client_id = settings.google_client_id
        self._client_secret = settings.google_client_secret.get_secret_value()
        self._settings = settings
        self._http = http

    @property
    def client_id(self) -> str:
        return self._client_id

    def authorization_url(
        self, *, state: str, code_challenge: str, redirect_uri: str, profile: str
    ) -> str:
        params = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPE_PROFILES[profile]),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",  # we need a refresh token for background sync
            "prompt": "consent",  # ensures Google returns a refresh token on reconnect
            "include_granted_scopes": "true",  # incremental authorization
        }
        return f"{self._settings.google_auth_url}?{urlencode(params)}"

    async def exchange_code(
        self, *, code: str, code_verifier: str, redirect_uri: str
    ) -> TokenGrant:
        data = await self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": code_verifier,
                "redirect_uri": redirect_uri,
            }
        )
        id_token = data.get("id_token")
        if not isinstance(id_token, str):
            raise GoogleOAuthError("invalid_token_response", "missing id_token")
        return self._grant(data, parse_id_token(id_token, self._client_id))

    async def refresh(self, refresh_token: str) -> TokenGrant:
        data = await self._token_request(
            {"grant_type": "refresh_token", "refresh_token": refresh_token}
        )
        return self._grant(data, None)

    async def revoke(self, token: str) -> bool:
        """Best-effort revocation. Returns False if Google could not be reached or refused."""
        try:
            response = await self._http.post(
                self._settings.google_revoke_url,
                data={"token": token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError:
            return False
        # 400 invalid_token means it is already revoked: the desired end state.
        return response.status_code in (200, 400)

    async def _token_request(self, form: dict[str, str]) -> dict[str, Any]:
        try:
            response = await self._http.post(
                self._settings.google_token_url,
                data={**form, "client_id": self._client_id, "client_secret": self._client_secret},
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise GoogleOAuthError("google_unreachable", reason=_transport_reason(exc)) from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise GoogleOAuthError(
                "invalid_token_response", reason=f"http_{response.status_code}"
            ) from exc
        if (
            response.status_code == 400
            and isinstance(data, dict)
            and data.get("error") == "invalid_grant"
        ):
            raise InvalidGrantError()
        if response.status_code != 200 or not isinstance(data, dict):
            error = data.get("error") if isinstance(data, dict) else None
            raise GoogleOAuthError(
                "token_request_failed",
                f"status {response.status_code} {error}",
                reason=str(error).lower() if error else f"http_{response.status_code}",
            )
        return data

    @staticmethod
    def _grant(data: dict[str, Any], identity: IdentityClaims | None) -> TokenGrant:
        access = data.get("access_token")
        if not isinstance(access, str) or not access:
            raise GoogleOAuthError("invalid_token_response", "missing access_token")
        refresh = data.get("refresh_token")
        scope = data.get("scope")
        return TokenGrant(
            access_token=access,
            expires_in=int(data.get("expires_in", 3600)),
            refresh_token=refresh if isinstance(refresh, str) and refresh else None,
            scopes=frozenset(scope.split()) if isinstance(scope, str) else frozenset(),
            identity=identity,
        )
