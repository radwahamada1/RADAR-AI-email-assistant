"""Bulk email actions and the optional cleanup (both act on Gmail; gmail.modify required)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.deps import CurrentAuthDep, SessionDep
from app.api.v1.mail import AccessDep
from app.core.errors import AppError
from app.models import CleanupRun, ConnectedAccount
from app.repositories import account_repository as accounts
from app.repositories import email_repository as emails
from app.repositories import intelligence_repository as intel
from app.services.cleanup import CleanupService
from app.services.inbox import MAX_BULK, BulkAction, InboxService

router = APIRouter()


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmailFilter(_Strict):
    """Same filters as GET /emails, so "select all matching" means exactly the visible list."""

    unread: bool = False
    category: str | None = Field(default=None, max_length=40, pattern="^[a-z_]+$")
    priority: list[Literal["critical", "high", "medium", "low"]] | None = None
    action_required: bool = False
    urgent: bool = False
    important: bool = False
    gmail_category: Literal["primary", "promotions", "social", "updates", "forums"] | None = None


class BulkIn(_Strict):
    action: BulkAction
    email_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_BULK)
    filter: EmailFilter | None = None
    label: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _selection(self) -> BulkIn:
        if not self.email_ids and self.filter is None:
            raise ValueError("Select emails or provide a filter")
        if self.action in ("add_label", "remove_label") and not self.label:
            raise ValueError("A label is required")
        return self


class BulkOut(BaseModel):
    requested: int
    applied: int
    failed: int
    skipped: int


@router.post("/emails/bulk", response_model=BulkOut, tags=["emails"])
async def bulk_action(
    body: BulkIn, auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> BulkOut:
    ids = list(body.email_ids)
    if body.filter is not None:
        f = body.filter
        ids = await emails.ids_matching(
            session,
            auth.user.id,
            limit=MAX_BULK,
            unread_only=f.unread,
            category=f.category,
            priority_levels=list(f.priority) if f.priority else None,
            action_required=f.action_required,
            urgent=f.urgent,
            important=f.important,
            gmail_category=f.gmail_category,
        )
    r = await InboxService(session, access).apply(auth.user.id, ids, body.action, label=body.label)
    return BulkOut(requested=r.requested, applied=r.applied, failed=r.failed, skipped=r.skipped)


# --- cleanup ------------------------------------------------------------------------------


class CleanupItem(BaseModel):
    id: uuid.UUID
    from_name: str | None
    from_address: str | None
    subject: str | None
    internal_date: datetime
    category: str


class CleanupPreviewOut(BaseModel):
    enabled: bool
    categories: list[str]
    older_than_days: int
    candidates: int
    protected: int
    total_in_categories: int
    sample: list[CleanupItem]
    can_manage_inbox: bool
    last_run_at: datetime | None
    next_run_at: datetime | None


class CleanupRunOut(BaseModel):
    id: uuid.UUID
    trigger: str
    status: str
    categories: list[str]
    older_than_days: int
    candidates: int
    trashed: int
    protected: int
    error: str | None
    started_at: datetime
    finished_at: datetime | None
    undone_at: datetime | None
    can_undo: bool


def run_out(r: CleanupRun) -> CleanupRunOut:
    return CleanupRunOut(
        id=r.id,
        trigger=r.trigger,
        status=r.status,
        categories=list(r.categories),
        older_than_days=r.older_than_days,
        candidates=r.candidates,
        trashed=r.trashed,
        protected=r.protected,
        error=r.error,
        started_at=r.started_at,
        finished_at=r.finished_at,
        undone_at=r.undone_at,
        can_undo=r.status == "completed" and bool(r.message_ids),
    )


async def _account(session: SessionDep, user_id: uuid.UUID) -> ConnectedAccount:
    account = next(
        (a for a in await accounts.list_for_user(session, user_id) if a.status == "active"), None
    )
    if account is None:
        raise AppError("Connect a Gmail account first")
    return account


@router.get("/cleanup/preview", response_model=CleanupPreviewOut, tags=["cleanup"])
async def cleanup_preview(
    auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> CleanupPreviewOut:
    from datetime import timedelta

    from app.services.inbox import can_manage

    prefs = await intel.get_preferences(session, auth.user.id)
    account = await _account(session, auth.user.id)
    p = await CleanupService(session, access).preview(
        auth.user.id,
        account.id,
        categories=list(prefs.cleanup_categories),
        older_than_days=prefs.cleanup_older_than_days,
    )
    next_run = None
    if prefs.cleanup_enabled:
        next_run = (
            prefs.cleanup_last_run_at + timedelta(days=prefs.cleanup_interval_days)
            if prefs.cleanup_last_run_at
            else datetime.now(prefs.updated_at.tzinfo)
        )
    return CleanupPreviewOut(
        enabled=prefs.cleanup_enabled,
        categories=list(prefs.cleanup_categories),
        older_than_days=prefs.cleanup_older_than_days,
        candidates=len(p.candidates),
        protected=p.protected,
        total_in_categories=p.total_in_categories,
        sample=[
            CleanupItem(
                id=c.email.id,
                from_name=c.email.from_name,
                from_address=c.email.from_address,
                subject=c.email.subject,
                internal_date=c.email.internal_date,
                category=c.category,
            )
            for c in p.candidates[:50]
        ],
        can_manage_inbox=can_manage(account),
        last_run_at=prefs.cleanup_last_run_at,
        next_run_at=next_run,
    )


@router.post("/cleanup/run", response_model=CleanupRunOut, status_code=201, tags=["cleanup"])
async def cleanup_run(
    auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> CleanupRunOut:
    account = await _account(session, auth.user.id)
    run = await CleanupService(session, access).run(auth.user.id, account, trigger="manual")
    return run_out(run)


@router.get("/cleanup/runs", response_model=list[CleanupRunOut], tags=["cleanup"])
async def cleanup_runs(
    auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> list[CleanupRunOut]:
    return [run_out(r) for r in await CleanupService(session, access).history(auth.user.id)]


@router.post("/cleanup/runs/{run_id}/undo", response_model=CleanupRunOut, tags=["cleanup"])
async def cleanup_undo(
    run_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> CleanupRunOut:
    return run_out(await CleanupService(session, access).undo(auth.user.id, run_id))
