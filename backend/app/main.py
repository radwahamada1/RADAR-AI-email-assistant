"""Application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.llm import build_gateway
from app.api.v1.router import api_router
from app.core.config import Environment, Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from app.database.session import create_engine, create_session_factory
from app.security.rate_limit import RateLimiter
from app.security.vault import KeyRing, Vault

log = get_logger("radar.app")


def build_http_client() -> httpx.AsyncClient:
    """Shared client for Google APIs: bounded timeouts and connection pool, no redirects."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=5.0),
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
        follow_redirects=False,
        headers={"User-Agent": "radar-backend"},
    )


def build_vault(settings: Settings) -> Vault | None:
    if settings.token_keys is None:
        return None
    return Vault(
        KeyRing.from_config(settings.token_keys.get_secret_value(), settings.token_active_key)
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings)
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.http = build_http_client()
        log.info(
            "app_started",
            environment=settings.environment.value,
            google_configured=settings.google_configured,
            llm_provider=settings.llm_provider,
            ai_configured=settings.ai_configured,
            llm_model=settings.active_llm_model if settings.ai_configured else None,
        )
        try:
            yield
        finally:
            await app.state.http.aclose()
            await engine.dispose()

    is_prod = settings.environment is Environment.PRODUCTION
    app = FastAPI(
        title="RADAR API",
        version="0.1.0",
        lifespan=lifespan,
        # Interactive docs only outside production.
        docs_url=None if is_prod else "/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/openapi.json",
    )
    app.state.settings = settings
    app.state.vault = build_vault(settings)
    app.state.rate_limiters = {
        "auth_start": RateLimiter(limit=20, window_s=60),
        "auth_callback": RateLimiter(limit=10, window_s=60),
        "auth_refresh": RateLimiter(limit=30, window_s=60),
        "sync_request": RateLimiter(limit=6, window_s=60),
        "assistant": RateLimiter(limit=20, window_s=60),
    }
    app.state.llm = build_gateway(settings)  # None unless the selected provider has a key

    # Starlette applies the last-added middleware outermost:
    # RequestContext → BodySizeLimit → CORS → app
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=False,  # bearer tokens, not cookies
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(RequestContextMiddleware)

    install_error_handlers(app)
    app.include_router(api_router)
    return app
