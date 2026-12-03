from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import CurrentAuthDep, SessionDep
from app.services import notifications

router = APIRouter(tags=["notifications"])


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    body: str
    ref_type: str | None
    ref_id: str | None
    created_at: datetime
    category: str = "reminder"
    read: bool = False


class NotificationList(BaseModel):
    items: list[NotificationOut]


class CenterOut(BaseModel):
    items: list[NotificationOut]
    unread: int


class AckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[uuid.UUID] = Field(max_length=50)


class AckOut(BaseModel):
    acknowledged: int


class SelectionIn(BaseModel):
    """Either explicit ids, or ``all: true`` for every open notification."""

    model_config = ConfigDict(extra="forbid")
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    all: bool = False
    unread: bool = False  # mark as unread instead of read (read endpoint only)


class ChangedOut(BaseModel):
    changed: int
    unread: int


class CountOut(BaseModel):
    unread: int


def _out(n: object) -> NotificationOut:
    from app.models import Notification

    assert isinstance(n, Notification)
    return NotificationOut(
        id=n.id,
        kind=n.kind,
        title=n.title,
        body=n.body,
        ref_type=n.ref_type,
        ref_id=n.ref_id,
        created_at=n.created_at,
        category=n.category,
        read=n.read_at is not None,
    )


@router.get("/notifications", response_model=NotificationList)
async def list_pending(auth: CurrentAuthDep, session: SessionDep) -> NotificationList:
    """Undelivered notifications for desktop popups (polled by the service worker)."""
    rows = await notifications.pending_for(session, auth.user.id)
    return NotificationList(items=[_out(n) for n in rows])


@router.post("/notifications/ack", response_model=AckOut)
async def acknowledge(body: AckIn, auth: CurrentAuthDep, session: SessionDep) -> AckOut:
    return AckOut(acknowledged=await notifications.mark_delivered(session, auth.user.id, body.ids))


@router.get("/notifications/center", response_model=CenterOut)
async def notification_center(
    auth: CurrentAuthDep, session: SessionDep, unread_only: bool = False
) -> CenterOut:
    rows = await notifications.center(session, auth.user.id, unread_only=unread_only)
    return CenterOut(
        items=[_out(n) for n in rows],
        unread=await notifications.unread_count(session, auth.user.id),
    )


@router.get("/notifications/unread-count", response_model=CountOut)
async def unread_count(auth: CurrentAuthDep, session: SessionDep) -> CountOut:
    return CountOut(unread=await notifications.unread_count(session, auth.user.id))


@router.post("/notifications/read", response_model=ChangedOut)
async def mark_read(body: SelectionIn, auth: CurrentAuthDep, session: SessionDep) -> ChangedOut:
    changed = await notifications.mark_read(
        session, auth.user.id, None if body.all else body.ids, unread=body.unread
    )
    return ChangedOut(
        changed=changed, unread=await notifications.unread_count(session, auth.user.id)
    )


@router.post("/notifications/dismiss", response_model=ChangedOut)
async def dismiss(body: SelectionIn, auth: CurrentAuthDep, session: SessionDep) -> ChangedOut:
    changed = await notifications.dismiss(session, auth.user.id, None if body.all else body.ids)
    return ChangedOut(
        changed=changed, unread=await notifications.unread_count(session, auth.user.id)
    )
