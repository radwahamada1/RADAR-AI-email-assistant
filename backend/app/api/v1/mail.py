"""Connected accounts, sync control, and read access to synced email."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import CurrentAuthDep, SessionDep, get_google_access
from app.models import Email, EmailInsight, Task
from app.repositories import intelligence_repository as intel
from app.schemas.mail import (
    AccountList,
    AccountOut,
    AddressOut,
    AttachmentOut,
    DisconnectResult,
    EmailDetailOut,
    EmailPage,
    EmailSummary,
    FactOut,
    InsightOut,
    SyncRequested,
    TaskOut,
    ThreadOut,
)
from app.services.account_service import AccountService
from app.services.email_service import EmailService
from app.services.google_access import GoogleAccess

router = APIRouter()

AccessDep = Annotated[GoogleAccess | None, Depends(get_google_access)]
Priority = Literal["critical", "high", "medium", "low"]


def summary_of(e: Email, insight: EmailInsight | None = None) -> EmailSummary:
    return EmailSummary(
        id=e.id,
        thread_id=e.thread_id,
        from_name=e.from_name,
        from_address=e.from_address,
        subject=e.subject,
        snippet=e.snippet,
        internal_date=e.internal_date,
        is_unread=e.is_unread,
        labels=e.gmail_label_ids,
        has_attachments=bool(e.attachments),
        categories=list(e.labels),
        uncertain_categories=list(e.uncertain_labels),
        priority_level=e.priority_level,
        priority_score=e.priority_score,
        summary=insight.summary if insight else None,
        action_required=bool(e.action_required or (insight and insight.action_required)),
        urgent=e.urgent,
        important=(e.priority_level in ("critical", "high"))
        or bool({"IMPORTANT", "STARRED"} & set(e.gmail_label_ids)),
        insight_state=e.insight_state,
    )


def task_out(t: Task, subject: str | None = None) -> TaskOut:
    return TaskOut(
        id=t.id,
        title=t.title,
        description=t.description,
        status=t.status,
        priority=t.priority,
        origin=t.origin,
        due_at=t.due_at,
        due_precision=t.due_precision,
        due_text=t.due_text,
        confidence=t.confidence,
        evidence=t.evidence,
        source_email_id=t.source_email_id,
        source_subject=subject,
        created_at=t.created_at,
        category=t.category,
        remind_at=t.remind_at,
        user_edited=t.user_edited,
    )


@router.get("/accounts", response_model=AccountList, tags=["accounts"])
async def list_accounts(
    auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> AccountList:
    views = await AccountService(session, access).list_accounts(auth.user.id)
    return AccountList(
        accounts=[
            AccountOut(
                id=v.account.id,
                email=v.account.email,
                status=v.account.status,
                sync_state=v.account.sync_state,
                initial_sync_completed_at=v.account.initial_sync_completed_at,
                last_synced_at=v.account.last_synced_at,
                last_sync_error=v.account.last_sync_error,
                email_count=v.email_count,
                pending_jobs=v.pending_jobs,
                scopes=v.account.granted_scopes,
            )
            for v in views
        ]
    )


@router.delete(
    "/accounts/{account_id}", response_model=DisconnectResult, status_code=202, tags=["accounts"]
)
async def disconnect_account(
    account_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> DisconnectResult:
    """Revoke Google access, delete the stored credential, and purge synced data."""
    revoked = await AccountService(session, access).disconnect(auth.user.id, account_id)
    return DisconnectResult(google_revoked=revoked)


@router.post("/sync", response_model=SyncRequested, status_code=202, tags=["sync"])
async def request_sync(
    request: Request, auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> SyncRequested:
    request.app.state.rate_limiters["sync_request"].hit(str(auth.user.id))
    if access is None:
        return SyncRequested(queued=0)
    return SyncRequested(queued=await AccountService(session, access).request_sync(auth.user.id))


@router.get("/emails", response_model=EmailPage, tags=["emails"])
async def list_emails(
    auth: CurrentAuthDep,
    session: SessionDep,
    access: AccessDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    unread: bool = False,
    category: Annotated[str | None, Query(max_length=40, pattern="^[a-z_]+$")] = None,
    priority: Annotated[list[Priority] | None, Query()] = None,
    action_required: bool = False,
    urgent: bool = False,
    important: bool = False,
    gmail_category: Annotated[
        Literal["primary", "promotions", "social", "updates", "forums"] | None, Query()
    ] = None,
) -> EmailPage:
    rows, next_cursor = await EmailService(session, access).list_page(
        auth.user.id,
        limit=limit,
        cursor=cursor,
        unread_only=unread,
        category=category,
        priority_levels=list(priority) if priority else None,
        action_required=action_required,
        urgent=urgent,
        gmail_category=gmail_category,
        important=important,
    )
    insights = await intel.summaries_for(session, [e.id for e in rows])
    return EmailPage(
        items=[summary_of(e, insights.get(e.id)) for e in rows], next_cursor=next_cursor
    )


@router.get("/emails/{email_id}", response_model=EmailDetailOut, tags=["emails"])
async def get_email(
    email_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> EmailDetailOut:
    """Metadata, classification, priority reasons, AI insight, tasks, and the visible text body
    fetched live from Gmail (not stored)."""
    detail = await EmailService(session, access).detail(auth.user.id, email_id)
    e = detail.email
    insight = await intel.insight_for_email(session, auth.user.id, e.id)
    tasks = await intel.tasks_for_email(session, auth.user.id, e.id)
    return EmailDetailOut(
        **summary_of(e, insight).model_dump(),
        to=[AddressOut(**a) for a in e.to_addresses],
        cc=[AddressOut(**a) for a in e.cc_addresses],
        attachments=[AttachmentOut(**a) for a in e.attachments],
        body_text=detail.text,
        body_truncated=detail.truncated,
        label_scores=dict(e.label_scores),
        priority_reasons=list(e.priority_reasons),
        labels_corrected=e.labels_corrected,
        insight=InsightOut(
            summary=insight.summary,
            purpose=insight.purpose,
            action_required=insight.action_required,
            facts=[FactOut(**f) for f in insight.facts],
            next_steps=list(insight.next_steps),
            people=list(insight.people),
            model=insight.llm_model,
            created_at=insight.created_at,
        )
        if insight
        else None,
        tasks=[task_out(t) for t in tasks],
    )


@router.get("/threads/{thread_id}", response_model=ThreadOut, tags=["emails"])
async def get_thread(
    thread_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> ThreadOut:
    thread, rows = await EmailService(session, access).thread(auth.user.id, thread_id)
    insights = await intel.summaries_for(session, [e.id for e in rows])
    return ThreadOut(
        id=thread.id,
        subject=thread.subject,
        last_message_at=thread.last_message_at,
        message_count=thread.message_count,
        emails=[summary_of(e, insights.get(e.id)) for e in rows],
    )
