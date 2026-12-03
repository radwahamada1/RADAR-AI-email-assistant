"""FastAPI dependencies shared by routers.

Identity is derived ONLY from the bearer token. No endpoint accepts a user id from the client.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ServiceNotConfiguredError, UnauthenticatedError
from app.database.session import session_scope
from app.integrations.google_oauth.client import GoogleOAuthClient
from app.models import AuthSession, User
from app.security.vault import Vault
from app.services.auth_service import AuthService
from app.services.google_access import GoogleAccess


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in session_scope(request.app.state.session_factory):
        yield session


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_http(request: Request) -> httpx.AsyncClient:
    http: httpx.AsyncClient = request.app.state.http
    return http


def get_vault(request: Request) -> Vault:
    vault: Vault | None = request.app.state.vault
    if vault is None:
        raise ServiceNotConfiguredError("Token encryption keys are not configured")
    return vault


def get_oauth(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> GoogleOAuthClient | None:
    return GoogleOAuthClient(settings, http) if settings.google_configured else None


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


def get_auth_service(
    session: SessionDep,
    settings: SettingsDep,
    vault: Annotated[Vault, Depends(get_vault)],
    oauth: Annotated[GoogleOAuthClient | None, Depends(get_oauth)],
) -> AuthService:
    return AuthService(session, settings, vault, oauth)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


@dataclass(frozen=True, slots=True)
class CurrentAuth:
    user: User
    session: AuthSession


async def get_current_auth(request: Request, service: AuthServiceDep) -> CurrentAuth:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise UnauthenticatedError()
    user, auth_session = await service.authenticate(token.strip())
    return CurrentAuth(user=user, session=auth_session)


CurrentAuthDep = Annotated[CurrentAuth, Depends(get_current_auth)]


def get_google_access(request: Request) -> GoogleAccess | None:
    settings: Settings = request.app.state.settings
    vault: Vault | None = request.app.state.vault
    if not settings.google_configured or vault is None:
        return None
    return GoogleAccess(settings, request.app.state.http, vault)
