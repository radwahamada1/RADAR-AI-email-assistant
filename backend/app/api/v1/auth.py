from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.api.deps import AuthServiceDep, CurrentAuthDep
from app.schemas.auth import (
    GoogleCallbackRequest,
    GoogleStartRequest,
    GoogleStartResponse,
    RefreshRequest,
    TokenResponse,
    UserOut,
)
from app.security.rate_limit import client_ip
from app.services.auth_service import IssuedTokens

router = APIRouter(tags=["auth"])


def _limit(request: Request, name: str) -> None:
    request.app.state.rate_limiters[name].hit(client_ip(request))


def _tokens(issued: IssuedTokens) -> TokenResponse:
    u = issued.user
    return TokenResponse(
        access_token=issued.access_token,
        refresh_token=issued.refresh_token,
        expires_in=issued.expires_in,
        user=UserOut(id=u.id, email=u.primary_email, display_name=u.display_name),
    )


@router.post("/auth/google/start", response_model=GoogleStartResponse)
async def google_start(
    body: GoogleStartRequest, request: Request, service: AuthServiceDep
) -> GoogleStartResponse:
    """Begin Google sign-in. Returns the consent URL (with single-use state + PKCE challenge)."""
    _limit(request, "auth_start")
    flow = await service.start(redirect_uri=body.redirect_uri, profile=body.scope_profile)
    return GoogleStartResponse(authorization_url=flow.authorization_url, state=flow.state)


@router.post("/auth/google/callback", response_model=TokenResponse)
async def google_callback(
    body: GoogleCallbackRequest, request: Request, service: AuthServiceDep
) -> TokenResponse:
    """Finish sign-in: validate state, exchange the code server-side, start a RADAR session."""
    _limit(request, "auth_callback")
    issued = await service.complete(
        code=body.code, state=body.state, redirect_uri=body.redirect_uri
    )
    return _tokens(issued)


@router.post("/auth/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest, request: Request, service: AuthServiceDep) -> TokenResponse:
    """Rotate tokens. Reusing an old refresh token revokes the whole session family."""
    _limit(request, "auth_refresh")
    return _tokens(await service.refresh(body.refresh_token))


@router.post("/auth/logout", status_code=204)
async def logout(auth: CurrentAuthDep, service: AuthServiceDep) -> Response:
    await service.logout(auth.session)
    return Response(status_code=204)


@router.get("/me", response_model=UserOut)
async def me(auth: CurrentAuthDep) -> UserOut:
    u = auth.user
    return UserOut(id=u.id, email=u.primary_email, display_name=u.display_name)
