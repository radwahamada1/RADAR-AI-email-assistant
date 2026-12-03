"""RADAR calendar: events/meetings/appointments detected in email (or added by the user), shown
together with task deadlines. Entries and tasks stay separate records."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.api.deps import CurrentAuthDep, SessionDep
from app.api.v1.mail import AccessDep, task_out
from app.core.errors import AppError, NotFoundError
from app.models import CalendarEntry, Email, Task
from app.schemas.assistant import ProposalOut
from app.schemas.intelligence import CalendarEntryOut
from app.schemas.mail import TaskOut

router = APIRouter(tags=["calendar"])

Kind = Literal["event", "meeting", "appointment", "interview"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CalendarView(BaseModel):
    entries: list[CalendarEntryOut]
    deadlines: list[TaskOut]


class EntryCreate(_Strict):
    title: str = Field(min_length=1, max_length=200)
    starts_at: datetime
    ends_at: datetime | None = None
    all_day: bool = False
    location: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    kind: Kind = "event"

    @model_validator(mode="after")
    def _order(self) -> EntryCreate:
        if self.ends_at is not None and self.ends_at < self.starts_at:
            raise ValueError("ends_at must not be before starts_at")
        return self


class EntryUpdate(_Strict):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    all_day: bool | None = None
    location: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    kind: Kind | None = None
    status: Literal["suggested", "confirmed", "dismissed"] | None = None


def entry_out(c: CalendarEntry, subject: str | None = None) -> CalendarEntryOut:
    return CalendarEntryOut(
        id=c.id,
        title=c.title,
        description=c.description,
        location=c.location,
        kind=c.kind,
        starts_at=c.starts_at,
        ends_at=c.ends_at,
        all_day=c.all_day,
        status=c.status,
        origin=c.origin,
        confidence=c.confidence,
        evidence=c.evidence,
        source_email_id=c.source_email_id,
        source_subject=subject,
        google_event_id=c.google_event_id,
        user_edited=c.user_edited,
    )


async def _get(session: SessionDep, user_id: uuid.UUID, entry_id: uuid.UUID) -> CalendarEntry:
    row = (
        await session.execute(
            select(CalendarEntry).where(
                CalendarEntry.id == entry_id, CalendarEntry.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Calendar entry not found")
    return row


async def _subjects(session: SessionDep, ids: list[uuid.UUID]) -> dict[uuid.UUID, str | None]:
    if not ids:
        return {}
    rows = await session.execute(select(Email.id, Email.subject).where(Email.id.in_(ids)))
    return {r.id: r.subject for r in rows}


@router.get("/calendar", response_model=CalendarView)
async def calendar_range(
    auth: CurrentAuthDep,
    session: SessionDep,
    start: datetime,
    end: datetime,
    include_dismissed: Annotated[bool, Query()] = False,
) -> CalendarView:
    if end <= start or end - start > timedelta(days=62):
        raise AppError("The range must be positive and at most 62 days")
    stmt = select(CalendarEntry).where(
        CalendarEntry.user_id == auth.user.id,
        CalendarEntry.starts_at < end,
        # an entry is visible if it overlaps the range
        (CalendarEntry.ends_at.is_(None) & (CalendarEntry.starts_at >= start))
        | (CalendarEntry.ends_at >= start),
    )
    if not include_dismissed:
        stmt = stmt.where(CalendarEntry.status != "dismissed")
    entries = list((await session.execute(stmt.order_by(CalendarEntry.starts_at))).scalars())
    tasks = list(
        (
            await session.execute(
                select(Task)
                .where(
                    Task.user_id == auth.user.id,
                    Task.status.in_(["suggested", "confirmed", "done"]),
                    Task.due_precision.in_(["datetime", "date"]),
                    Task.due_at >= start,
                    Task.due_at < end,
                )
                .order_by(Task.due_at)
            )
        ).scalars()
    )
    ids = [x.source_email_id for x in entries if x.source_email_id] + [
        t.source_email_id for t in tasks if t.source_email_id
    ]
    subjects = await _subjects(session, ids)
    return CalendarView(
        entries=[
            entry_out(c, subjects.get(c.source_email_id) if c.source_email_id else None)
            for c in entries
        ],
        deadlines=[
            task_out(t, subjects.get(t.source_email_id) if t.source_email_id else None)
            for t in tasks
        ],
    )


@router.post("/calendar", response_model=CalendarEntryOut, status_code=201)
async def create_entry(
    body: EntryCreate, auth: CurrentAuthDep, session: SessionDep
) -> CalendarEntryOut:
    entry = CalendarEntry(
        user_id=auth.user.id,
        title=body.title,
        description=body.description,
        location=body.location,
        kind=body.kind,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        all_day=body.all_day,
        status="confirmed",
        origin="manual",
        user_edited=True,
        dedup_key=f"manual:{uuid.uuid4().hex}",
    )
    session.add(entry)
    await session.flush()
    await session.refresh(entry)
    return entry_out(entry)


@router.patch("/calendar/{entry_id}", response_model=CalendarEntryOut)
async def update_entry(
    entry_id: uuid.UUID, body: EntryUpdate, auth: CurrentAuthDep, session: SessionDep
) -> CalendarEntryOut:
    entry = await _get(session, auth.user.id, entry_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(entry, key, value)
    if entry.ends_at is not None and entry.ends_at < entry.starts_at:
        raise AppError("The end must not be before the start")
    entry.user_edited = True
    entry.updated_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(entry)
    return entry_out(entry)


@router.delete("/calendar/{entry_id}", status_code=204)
async def delete_entry(entry_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep) -> Response:
    entry = await _get(session, auth.user.id, entry_id)
    if entry.origin in ("rules", "extracted") and entry.source_email_id:
        # Tombstone: re-processing the email must not bring the event back.
        entry.status, entry.user_edited = "dismissed", True
    else:
        await session.delete(entry)
    await session.flush()
    return Response(status_code=204)


@router.post("/calendar/{entry_id}/google", response_model=ProposalOut, status_code=201)
async def propose_google_event(
    entry_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> ProposalOut:
    """Copy an entry to Google Calendar — as a proposal the user approves (existing flow)."""
    from app.api.v1.assistant import proposal_out
    from app.services.actions import ActionService

    entry = await _get(session, auth.user.id, entry_id)
    if access is None:
        raise AppError("Google is not configured")
    start = entry.starts_at
    end = entry.ends_at or start + (timedelta(days=1) if entry.all_day else timedelta(hours=1))
    proposal = await ActionService(session, access.settings, access).propose_calendar_event(
        auth.user.id,
        None,
        title=entry.title,
        start=start,
        end=end,
        description=entry.description or entry.evidence,
        attendees=[],
        source_email_id=entry.source_email_id,
    )
    return proposal_out(proposal)
