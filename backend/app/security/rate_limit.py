"""In-process sliding-window rate limiter.

Limits are per process: with N API instances the effective limit is up to N times higher. That
is acceptable for the MVP (abuse protection on auth endpoints, not billing). A shared store
(Postgres or Redis) replaces this if/when RADAR runs multiple API instances (Phase 9).
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import Request

from app.core.errors import RateLimitedError


@dataclass
class RateLimiter:
    limit: int
    window_s: float
    clock: Callable[[], float] = time.monotonic
    _hits: dict[str, deque[float]] = field(default_factory=lambda: defaultdict(deque))

    def hit(self, key: str) -> None:
        now = self.clock()
        bucket = self._hits[key]
        while bucket and bucket[0] <= now - self.window_s:
            bucket.popleft()
        if len(bucket) >= self.limit:
            retry_after = int(bucket[0] + self.window_s - now) + 1
            raise RateLimitedError("Too many requests, try again shortly", retry_after=retry_after)
        bucket.append(now)
        if len(self._hits) > 50_000:  # bound memory under key-spraying
            for stale in [k for k, v in self._hits.items() if not v][:10_000]:
                del self._hits[stale]


def client_ip(request: Request) -> str:
    # Behind a trusted proxy (Cloud Run) uvicorn's --proxy-headers sets request.client correctly.
    return request.client.host if request.client else "unknown"
