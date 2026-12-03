"""Append-only audit trail. ``details`` must never contain tokens or email content."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import scrub
from app.models import AuditLog

Actor = Literal["user", "system", "agent"]


async def record(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    actor: Actor,
    event_type: str,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            user_id=user_id,
            actor=actor,
            event_type=event_type,
            target_type=target_type,
            target_id=target_id,
            details=scrub(details or {}),  # defense in depth: same scrubber as logs
        )
    )
