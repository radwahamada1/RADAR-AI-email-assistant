"""Sign-in with Google and RADAR session management (business logic only, no HTTP)."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    AppError,
    GoogleClientConfigError,
    InvalidOAuthStateError,
    ScopeRequiredError,
    ServiceNotConfiguredError,
    UnauthenticatedError,
    UpstreamError,
)
from app.core.ids import uuid7
from app.core.logging import get_logger
from app.integrations.google_oauth.client import (
    REQUIRED_SCOPES,
    GoogleOAuthClient,
    GoogleOAuthError,
)
from app.models import AuthSession, User
from app.repositories import account_repository as accounts
from app.repositories import audit_repository as audit
from app.repositories import auth_repository as auth_repo
from app.repositories import job_repository as jobs
from app.security.tokens import ACCESS_PREFIX, REFRESH_PREFIX, hash_token, new_token, pkce_pair
from app.security.vault import SealedSecret, Vault

log = get_logger("radar.auth")

INITIAL_SYNC_JOB = "gmail.initial_sync"


@dataclass(frozen=True, slots=True)
class StartedFlow:
    authorization_url: str
    state: str


@dataclass(frozen=True, slots=True)
class IssuedTokens:
    access_token: str
    refresh_token: str
    expires_in: int
    user: User


def _now() -> datetime:
    return datetime.now(UTC)


def state_context(state_hash: bytes) -> str:
    return f"oauth_state:{state_hash.hex()}"


def credential_context(account_id: uuid.UUID) -> str:
    return f"oauth_credential:{account_id}"


_CLIENT_CONFIG_REASONS = {
    "invalid_client": "Google rejected the client ID or secret: check RADAR_GOOGLE_CLIENT_ID and "
    "RADAR_GOOGLE_CLIENT_SECRET (same OAuth client, Web application type).",
    "unauthorized_client": "This OAuth client may not use this flow: it must be a Web application "
    "client.",
    "redirect_uri_mismatch": "The redirect URI is not registered on the OAuth client: add it under "
    "Authorized redirect URIs.",
}


def _exchange_error(exc: GoogleOAuthError) -> AppError:
    reason = exc.reason or exc.code
    if exc.code == "token_request_failed" and exc.reason in _CLIENT_CONFIG_REASONS:
        return GoogleClientConfigError(_CLIENT_CONFIG_REASONS[exc.reason], reason=reason)
    if exc.code in {"invalid_grant", "invalid_id_token", "email_not_verified"}:
        detail = "Google sign-in could not be completed"
        if exc.reason == "id_token_expired_check_clock":
            detail = "Google's sign-in token looks expired: check this computer's date and time"
        elif exc.code == "email_not_verified":
            detail = "Your Google account's email address is not verified"
        return InvalidOAuthStateError(detail, reason=reason)
    if exc.code == "google_unreachable" and exc.reason == "tls_certificate_verify_failed":
        return UpstreamError(
            "Could not verify Google's TLS certificate (antivirus HTTPS scanning or a proxy?)",
            reason=reason,
        )
    return UpstreamError(reason=reason)


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        vault: Vault,
        oauth: GoogleOAuthClient | None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.vault = vault
        self.oauth = oauth

    # --- Google sign-in -----------------------------------------------------------------

    async def start(self, *, redirect_uri: str, profile: str = "base") -> StartedFlow:
        oauth = self._require_oauth()
        if redirect_uri not in self.settings.google_redirect_uris:
            # Exact match only: prevents codes being sent to an attacker-controlled redirect.
            raise InvalidOAuthStateError("Redirect URI is not registered for this backend")
        state = secrets.token_urlsafe(32)
        verifier, challenge = pkce_pair()
        state_hash = hash_token(state)
        now = _now()
        await auth_repo.create_oauth_state(
            self.session,
            state_hash=state_hash,
            sealed_verifier=self.vault.seal(verifier, context=state_context(state_hash)),
            redirect_uri=redirect_uri,
            scope_profile=profile,
            now=now,
            expires_at=now + timedelta(seconds=self.settings.oauth_state_ttl_s),
        )
        url = oauth.authorization_url(
            state=state, code_challenge=challenge, redirect_uri=redirect_uri, profile=profile
        )
        return StartedFlow(authorization_url=url, state=state)

    async def complete(self, *, code: str, state: str, redirect_uri: str) -> IssuedTokens:
        oauth = self._require_oauth()
        state_hash = hash_token(state)
        stored = await auth_repo.consume_oauth_state(
            self.session, state_hash=state_hash, now=_now()
        )
        # Commit consumption now: request errors below roll the transaction back, and a state
        # must never become reusable because the exchange failed.
        await self.session.commit()
        if stored is None:
            log.warning("oauth_callback_rejected", reason="state_unknown_expired_or_used")
            raise InvalidOAuthStateError(reason="state_unknown_expired_or_used")
        if stored.redirect_uri != redirect_uri:
            log.warning("oauth_callback_rejected", reason="redirect_uri_differs_from_start")
            raise InvalidOAuthStateError(reason="redirect_uri_differs_from_start")
        verifier = self.vault.open(
            SealedSecret(stored.code_verifier_ciphertext, stored.wrapped_dek, stored.key_version),
            context=state_context(state_hash),
        )
        try:
            grant = await oauth.exchange_code(
                code=code, code_verifier=verifier, redirect_uri=redirect_uri
            )
        except GoogleOAuthError as exc:
            # category/reason are RADAR categories and Google's OAuth error codes: never secrets.
            log.warning("oauth_exchange_failed", category=exc.code, reason=exc.reason)
            raise _exchange_error(exc) from exc
        assert grant.identity is not None

        missing = REQUIRED_SCOPES[stored.scope_profile] - grant.scopes
        if missing:
            # Granular consent: the user unticked Gmail access. Don't keep a useless grant.
            await oauth.revoke(grant.refresh_token or grant.access_token)
            raise ScopeRequiredError(
                "RADAR needs read access to Gmail. Please allow it on the Google consent screen.",
                scope_profile=stored.scope_profile,
            )

        identity = grant.identity
        user = await auth_repo.upsert_user(
            self.session, google_sub=identity.sub, email=identity.email, display_name=identity.name
        )
        account, needs_sync = await accounts.upsert_google_account(
            self.session,
            user_id=user.id,
            google_sub=identity.sub,
            email=identity.email,
            scopes=sorted(grant.scopes),
        )
        if grant.refresh_token:
            sealed = self.vault.seal(grant.refresh_token, context=credential_context(account.id))
            await accounts.store_credential(self.session, account_id=account.id, sealed=sealed)
        elif await accounts.get_credential(self.session, account.id) is None:
            raise UpstreamError("Google did not return offline access; please try again")

        if needs_sync:
            await jobs.enqueue(
                self.session,
                INITIAL_SYNC_JOB,
                {"account_id": str(account.id)},
                user_id=user.id,
                idempotency_key=f"{INITIAL_SYNC_JOB}:{account.id}:{state_hash.hex()[:16]}",
            )
        await audit.record(
            self.session,
            user_id=user.id,
            actor="user",
            event_type="account.connected",
            target_type="connected_account",
            target_id=str(account.id),
            details={"scopes": sorted(grant.scopes), "initial_sync_enqueued": needs_sync},
        )
        return await self._issue(user, family_id=uuid7())

    # --- RADAR sessions -----------------------------------------------------------------

    async def authenticate(self, access_token: str) -> tuple[User, AuthSession]:
        if not access_token.startswith(ACCESS_PREFIX):
            raise UnauthenticatedError()
        row = await auth_repo.find_active_by_access_hash(
            self.session, hash_token(access_token), _now()
        )
        if row is None:
            raise UnauthenticatedError()
        user = await auth_repo.get_user(self.session, row.user_id)
        if user is None or user.deleted_at is not None:
            raise UnauthenticatedError()
        return user, row

    async def refresh(self, refresh_token: str) -> IssuedTokens:
        if not refresh_token.startswith(REFRESH_PREFIX):
            raise UnauthenticatedError()
        now = _now()
        row = await auth_repo.lock_by_refresh_hash(self.session, hash_token(refresh_token))
        if row is None or row.revoked_at is not None or row.expires_at <= now:
            raise UnauthenticatedError()
        if row.rotated_at is not None:
            # A refresh token was used twice: one of the copies is stolen. Kill the family.
            await auth_repo.revoke_family(self.session, row.family_id, now)
            await audit.record(
                self.session,
                user_id=row.user_id,
                actor="system",
                event_type="auth.refresh_token_reuse",
                target_type="session_family",
                target_id=str(row.family_id),
            )
            log.warning("refresh_token_reuse_detected", family_id=str(row.family_id))
            # Commit before raising: the error response rolls the request transaction back,
            # which would otherwise undo the revocation.
            await self.session.commit()
            raise UnauthenticatedError()
        await auth_repo.mark_rotated(self.session, row.id, now)
        user = await auth_repo.get_user(self.session, row.user_id)
        if user is None or user.deleted_at is not None:
            raise UnauthenticatedError()
        return await self._issue(user, family_id=row.family_id)

    async def logout(self, current: AuthSession) -> None:
        await auth_repo.revoke_family(self.session, current.family_id, _now())

    async def _issue(self, user: User, *, family_id: uuid.UUID) -> IssuedTokens:
        now = _now()
        access, refresh = new_token(ACCESS_PREFIX), new_token(REFRESH_PREFIX)
        await auth_repo.create_session(
            self.session,
            user_id=user.id,
            family_id=family_id,
            access_token_hash=hash_token(access),
            access_expires_at=now + timedelta(seconds=self.settings.access_token_ttl_s),
            refresh_token_hash=hash_token(refresh),
            expires_at=now + timedelta(seconds=self.settings.refresh_token_ttl_s),
        )
        return IssuedTokens(access, refresh, self.settings.access_token_ttl_s, user)

    def _require_oauth(self) -> GoogleOAuthClient:
        if self.oauth is None:
            raise ServiceNotConfiguredError()
        return self.oauth
