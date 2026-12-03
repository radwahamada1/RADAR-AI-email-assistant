"""Structured logging with mandatory scrubbing of secrets and email content.

Policy (see docs/SECURITY.md): logs must never contain access/refresh tokens, authorization
headers, cookies, or email bodies. The scrubber below runs on every log event, including
nested dicts/lists, and also masks token-shaped strings that appear in free text.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog

REDACTED = "[REDACTED]"

# Keys whose values are always dropped, matched case-insensitively against the key name.
_SENSITIVE_KEY_PATTERN = re.compile(
    r"(authorization|cookie|password|passwd|secret|token|api[_-]?key|credential|"
    r"refresh|access[_-]?code|^code$|^state$|body|html|text_content|^content$|snippet|"
    r"^email_text$|^raw$|private[_-]?key)",
    re.IGNORECASE,
)

# Token-shaped substrings inside otherwise innocuous strings.
_TOKEN_PATTERNS = (
    re.compile(r"(?i)bearer\s+[a-z0-9._~+/=-]{8,}"),
    re.compile(r"ya29\.[A-Za-z0-9._-]{10,}"),  # Google OAuth access tokens
    re.compile(r"1//[A-Za-z0-9._-]{10,}"),  # Google OAuth refresh tokens
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),  # Anthropic API keys
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),  # JWTs
)

_MAX_DEPTH = 6

# Usage metrics that match the sensitive pattern by name but carry no secret.
_SAFE_KEYS = frozenset({"input_tokens", "output_tokens", "total_tokens", "token_count"})


def _is_sensitive_key(key: str) -> bool:
    return key.lower() not in _SAFE_KEYS and bool(_SENSITIVE_KEY_PATTERN.search(key))


def _scrub_string(value: str) -> str:
    for pattern in _TOKEN_PATTERNS:
        value = pattern.sub(REDACTED, value)
    return value


def scrub(value: Any, _depth: int = 0) -> Any:
    """Return a copy of ``value`` with sensitive keys and token-like strings redacted."""
    if _depth > _MAX_DEPTH:
        return REDACTED
    if isinstance(value, Mapping):
        return {
            k: (REDACTED if _is_sensitive_key(str(k)) else scrub(v, _depth + 1))
            for k, v in value.items()
        }
    if isinstance(value, list | tuple | set | frozenset):
        return [scrub(v, _depth + 1) for v in value]
    if isinstance(value, str):
        return _scrub_string(value)
    return value


def scrub_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    scrubbed: dict[str, Any] = scrub(dict(event_dict))
    # The human-readable message itself is kept but token-scrubbed.
    if isinstance(scrubbed.get("event"), str):
        scrubbed["event"] = _scrub_string(scrubbed["event"])
    return scrubbed


def configure_logging(level: str = "INFO", json: bool = True) -> None:
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.format_exc_info,
        scrub_processor,  # last before rendering so nothing bypasses it
    ]
    renderer: Any = structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[*shared, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )
    # Route stdlib logging (uvicorn, sqlalchemy, alembic) through the same level.
    logging.basicConfig(level=level, stream=sys.stdout, format="%(levelname)s %(name)s %(message)s")
    # SQLAlchemy echo would print bound parameters, which can contain user data.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> Any:
    return structlog.get_logger(name)
