"""Error model: RFC 7807 problem+json responses with stable machine-readable codes.

Clients depend on ``code``; ``detail`` is human-readable and must never include internal
information (stack traces, SQL, tokens). Unexpected exceptions are logged server-side with a
request id and returned as a generic 500.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger

PROBLEM_JSON = "application/problem+json"
_TYPE_BASE = "https://radar.app/errors/"

log = get_logger(__name__)


class AppError(Exception):
    """Base class for expected, client-visible errors."""

    status: int = 400
    code: str = "bad_request"
    title: str = "Bad request"

    def __init__(self, detail: str | None = None, **extra: Any) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.extra = extra


class NotFoundError(AppError):
    # Also used for resources owned by other users, so existence is not leaked.
    status, code, title = 404, "not_found", "Not found"


class UnauthenticatedError(AppError):
    status, code, title = 401, "unauthenticated", "Authentication required"


class ForbiddenError(AppError):
    status, code, title = 403, "forbidden", "Forbidden"


class RateLimitedError(AppError):
    status, code, title = 429, "rate_limited", "Too many requests"


class PayloadTooLargeError(AppError):
    status, code, title = 413, "payload_too_large", "Request body too large"


class InvalidOAuthStateError(AppError):
    status, code, title = 400, "invalid_oauth_state", "Sign-in session expired or invalid"


class ScopeRequiredError(AppError):
    status, code, title = 403, "scope_required", "Additional Google permission required"


class ReauthRequiredError(AppError):
    status, code, title = 409, "reauth_required", "Google access expired"


class ServiceNotConfiguredError(AppError):
    status, code, title = 503, "google_not_configured", "Google sign-in is not configured"


class GoogleClientConfigError(AppError):
    """Google rejected the OAuth client itself (wrong id/secret, unregistered redirect URI)."""

    status, code, title = 502, "google_client_misconfigured", "Google rejected RADAR's OAuth client"


class UpstreamError(AppError):
    status, code, title = 502, "upstream_error", "Google could not be reached"


def problem(
    status: int, code: str, title: str, detail: str, request: Request, **extra: Any
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": _TYPE_BASE + code.replace("_", "-"),
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
        "request_id": getattr(request.state, "request_id", None),
        **extra,
    }
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


_HTTP_CODES = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "payload_too_large",
    429: "rate_limited",
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        response = problem(exc.status, exc.code, exc.title, exc.detail, request, **exc.extra)
        if isinstance(exc, RateLimitedError) and "retry_after" in exc.extra:
            response.headers["Retry-After"] = str(exc.extra["retry_after"])
        if isinstance(exc, UnauthenticatedError):
            response.headers["WWW-Authenticate"] = "Bearer"
        return response

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Report locations and messages only; never echo the submitted input back.
        errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", "")} for e in exc.errors()]
        return problem(
            422,
            "validation_error",
            "Validation error",
            "Request is invalid",
            request,
            errors=errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "http_error")
        title = str(exc.detail) if exc.status_code < 500 else "Server error"
        return problem(exc.status_code, code, title, title, request)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_exception", exc_type=type(exc).__name__, path=request.url.path)
        return problem(500, "internal_error", "Server error", "Unexpected error", request)
