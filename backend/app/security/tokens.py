"""Opaque bearer tokens for RADAR sessions.

Tokens are random (256 bits) and prefixed so secret scanners and log scrubbers can recognise
them (``rdr_at_`` access, ``rdr_rt_`` refresh). Only SHA-256 hashes are stored, so a database
leak does not yield usable tokens. Opaque tokens (rather than JWTs) are revocable instantly.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

ACCESS_PREFIX = "rdr_at_"
REFRESH_PREFIX = "rdr_rt_"


def new_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def constant_time_equal(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)


def pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, S256 code_challenge) per RFC 7636."""
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    return verifier, challenge.decode()
