"""Classification feedback, analysis requests, tasks, job applications, dashboard, preferences."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Response
from sqlalchemy import func, select

from app.ai.llm import build_gateway
from app.api.deps import CurrentAuthDep, SessionDep
from app.api.v1.calendar import entry_out
from app.api.v1.mail import AccessDep, summary_of, task_out
from app.core.errors import AppError, NotFoundError
from app.models import (
    ActionProposal,
    CalendarEntry,
    ConnectedAccount,
    Email,
    JobApplication,
    Notification,
    Task,
    UserPreferences,
)
from app.repositories import account_repository as accounts
from app.repositories import email_repository as emails
from app.repositories import intelligence_repository as intel
from app.schemas.intelligence import (
    AnalyzeQueued,
    Capabilities,
    DashboardOut,
    JobEventOut,
    JobList,
    JobOut,
    JobUpdateIn,
    LabelCorrection,
    PreferencesIn,
    PreferencesOut,
    SenderRuleIn,
    SenderRuleOut,
    TaskCreate,
    TaskList,
    TaskUpdate,
)
from app.schemas.mail import TaskOut
from app.services.processing import Processor
from radar_ml.taxonomy import LABELS

router = APIRouter()
VALID_LABELS = {label.value for label in LABELS}


def job_out(app: JobApplication, events: list[JobEventOut] | None = None) -> JobOut:
    return JobOut(
        id=app.id,
        company=app.company,
        position=app.position,
        status=app.status,
        applied_on=app.applied_on,
        next_interview_at=app.next_interview_at,
        next_action=app.next_action,
        follow_up_on=app.follow_up_on,
        last_activity_at=app.last_activity_at,
        events=events or [],
    )


# --- email intelligence actions ---


@router.post("/emails/{email_id}/labels", status_code=204, tags=["emails"])
async def correct_labels(
    email_id: uuid.UUID, body: LabelCorrection, auth: CurrentAuthDep, session: SessionDep
) -> Response:
    """User correction of RADAR categories. Stored as feedback for evaluating the classifier."""
    unknown = set(body.labels) - VALID_LABELS
    if unknown:
        raise AppError(f"Unknown labels: {', '.join(sorted(unknown))}")
    email = await emails.get_for_user(session, auth.user.id, email_id)
    if email is None:
        raise NotFoundError("Email not found")
    await intel.add_feedback(
        session,
        user_id=auth.user.id,
        email_id=email.id,
        previous_labels=list(email.labels),
        corrected_labels=sorted(set(body.labels)),
        model_version=email.classifier_version,
    )
    await intel.update_email(
        session,
        email.id,
        labels=sorted(set(body.labels)),
        uncertain_labels=[],
        labels_corrected=True,
    )
    return Response(status_code=204)


@router.post(
    "/emails/{email_id}/analyze", response_model=AnalyzeQueued, status_code=202, tags=["emails"]
)
async def analyze_email(
    email_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> AnalyzeQueued:
    email = await emails.get_for_user(session, auth.user.id, email_id)
    if email is None:
        raise NotFoundError("Email not found")
    if access is None:
        return AnalyzeQueued(queued=False, reason="google_not_configured")
    settings = access.settings
    if not settings.ai_configured:
        return AnalyzeQueued(queued=False, reason="ai_not_configured")
    processor = Processor(session, settings, access, build_gateway(settings))
    return AnalyzeQueued(queued=await processor.request_analysis(auth.user.id, email))


# --- tasks ---


async def _subjects(session: SessionDep, tasks: list[Task]) -> dict[uuid.UUID, str | None]:
    ids = [t.source_email_id for t in tasks if t.source_email_id]
    if not ids:
        return {}
    rows = await session.execute(select(Email.id, Email.subject).where(Email.id.in_(ids)))
    return {row.id: row.subject for row in rows}


@router.get("/tasks", response_model=TaskList, tags=["tasks"])
async def list_tasks(
    auth: CurrentAuthDep, session: SessionDep, include_closed: bool = False
) -> TaskList:
    tasks = await intel.list_tasks(session, auth.user.id, include_closed=include_closed)
    subjects = await _subjects(session, tasks)
    return TaskList(
        items=[
            task_out(t, subjects.get(t.source_email_id) if t.source_email_id else None)
            for t in tasks
        ]
    )


@router.post("/tasks", response_model=TaskOut, status_code=201, tags=["tasks"])
async def create_task(body: TaskCreate, auth: CurrentAuthDep, session: SessionDep) -> TaskOut:
    task = Task(
        user_id=auth.user.id,
        title=body.title,
        description=body.description,
        origin="manual",
        status="confirmed",
        priority=body.priority,
        due_at=body.due_at,
        due_precision="datetime" if body.due_at else "none",
        category=body.category,
        remind_at=body.remind_at,
        user_edited=True,
        dedup_key=f"manual:{uuid.uuid4().hex}",
    )
    session.add(task)
    await session.flush()
    await session.refresh(task)
    return task_out(task)


@router.delete("/tasks/{task_id}", status_code=204, tags=["tasks"])
async def delete_task(task_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep) -> Response:
    task = await intel.get_task(session, auth.user.id, task_id)
    if task is None:
        raise NotFoundError("Task not found")
    if task.origin in ("rules", "extracted") and task.source_email_id:
        # Keep a dismissed tombstone so re-processing the same email does not recreate it.
        task.status, task.user_edited = "dismissed", True
    else:
        await session.delete(task)
    await session.flush()
    return Response(status_code=204)


@router.patch("/tasks/{task_id}", response_model=TaskOut, tags=["tasks"])
async def update_task(
    task_id: uuid.UUID, body: TaskUpdate, auth: CurrentAuthDep, session: SessionDep
) -> TaskOut:
    task = await intel.get_task(session, auth.user.id, task_id)
    if task is None:
        raise NotFoundError("Task not found")
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(task, key, value)
    if "due_at" in changes and "due_precision" not in changes:
        task.due_precision = "datetime" if task.due_at else "none"
    if "due_at" in changes and "remind_at" not in changes:
        from app.services.automation import suggested_reminder

        task.remind_at = suggested_reminder(task.due_at, task.due_precision, datetime.now(UTC))
    if changes.get("status") == "done":
        task.completed_at = datetime.now(UTC)
    elif "status" in changes:
        task.completed_at = None
    task.user_edited = True  # automation never overwrites or supersedes it from now on
    await session.flush()
    await session.refresh(task)
    return task_out(task)


# --- job applications ---


@router.get("/jobs", response_model=JobList, tags=["jobs"])
async def list_jobs(auth: CurrentAuthDep, session: SessionDep) -> JobList:
    return JobList(
        items=[job_out(a) for a in await intel.list_job_applications(session, auth.user.id)]
    )


@router.get("/jobs/{app_id}", response_model=JobOut, tags=["jobs"])
async def get_job(app_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep) -> JobOut:
    app = await intel.get_job_application(session, auth.user.id, app_id)
    if app is None:
        raise NotFoundError("Application not found")
    events = await intel.job_events(session, auth.user.id, app.id)
    return job_out(
        app,
        [
            JobEventOut(
                stage=e.stage,
                occurred_at=e.occurred_at,
                note=e.note,
                source_email_id=e.source_email_id,
            )
            for e in events
        ],
    )


@router.patch("/jobs/{app_id}", response_model=JobOut, tags=["jobs"])
async def update_job(
    app_id: uuid.UUID, body: JobUpdateIn, auth: CurrentAuthDep, session: SessionDep
) -> JobOut:
    app = await intel.get_job_application(session, auth.user.id, app_id)
    if app is None:
        raise NotFoundError("Application not found")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(app, key, value)
    await session.flush()
    return job_out(app)


# --- dashboard ---


@router.get("/dashboard", response_model=DashboardOut, tags=["dashboard"])
async def dashboard(auth: CurrentAuthDep, session: SessionDep, access: AccessDep) -> DashboardOut:
    uid = auth.user.id
    now = datetime.now(UTC)
    since = now - timedelta(days=7)
    important = list(
        (
            await session.execute(
                select(Email)
                .where(
                    Email.user_id == uid,
                    Email.internal_date >= since,
                    Email.priority_level.in_(["critical", "high"]),
                    ~Email.gmail_label_ids.overlap(["DRAFT", "SPAM", "TRASH"]),
                )
                .order_by(Email.priority_score.desc(), Email.internal_date.desc())
                .limit(6)
            )
        ).scalars()
    )
    insights = await intel.summaries_for(session, [e.id for e in important])
    tasks = await intel.list_tasks(session, uid)
    subjects = await _subjects(session, tasks)
    end_today = now.replace(hour=23, minute=59, second=59)

    def out(t: Task) -> TaskOut:
        return task_out(t, subjects.get(t.source_email_id) if t.source_email_id else None)

    dated = [t for t in tasks if t.due_at is not None and t.due_precision != "vague"]
    jobs_all = await intel.list_job_applications(session, uid)
    unread = (
        await session.execute(
            select(func.count()).where(
                Email.user_id == uid, Email.is_unread.is_(True), Email.internal_date >= since
            )
        )
    ).scalar_one()
    pending = (
        await session.execute(
            select(func.count()).where(
                ActionProposal.user_id == uid,
                ActionProposal.status == "pending",
                ActionProposal.expires_at > now,
            )
        )
    ).scalar_one()
    prefs = await intel.get_preferences(session, uid)
    # "Needs your attention": unread mail that asks for action or is urgent, most pressing first.
    # Deterministic, so the briefing works without an AI key.
    attention = list(
        (
            await session.execute(
                select(Email)
                .where(
                    Email.user_id == uid,
                    Email.internal_date >= now - timedelta(days=14),
                    (Email.action_required.is_(True)) | (Email.urgent.is_(True)),
                    ~Email.gmail_label_ids.overlap(["DRAFT", "SPAM", "TRASH"]),
                    Email.gmail_label_ids.contains(["INBOX"]),
                )
                .order_by(
                    Email.urgent.desc(), Email.priority_score.desc(), Email.internal_date.desc()
                )
                .limit(8)
            )
        ).scalars()
    )
    attention_insights = await intel.summaries_for(session, [e.id for e in attention])
    upcoming = list(
        (
            await session.execute(
                select(CalendarEntry)
                .where(
                    CalendarEntry.user_id == uid,
                    CalendarEntry.status != "dismissed",
                    CalendarEntry.starts_at >= now - timedelta(hours=1),
                    CalendarEntry.starts_at < now + timedelta(days=7),
                )
                .order_by(CalendarEntry.starts_at)
                .limit(6)
            )
        ).scalars()
    )
    unread_notes = (
        await session.execute(
            select(func.count()).where(
                Notification.user_id == uid,
                Notification.read_at.is_(None),
                Notification.dismissed_at.is_(None),
            )
        )
    ).scalar_one()
    return DashboardOut(
        needs_attention=[summary_of(e, attention_insights.get(e.id)) for e in attention],
        upcoming_events=[entry_out(c) for c in upcoming],
        unread_notifications=int(unread_notes),
        important=[summary_of(e, insights.get(e.id)) for e in important],
        overdue=[out(t) for t in dated if t.due_at and t.due_at < now][:10],
        due_today=[out(t) for t in dated if t.due_at and now <= t.due_at <= end_today][:10],
        due_soon=[
            out(t) for t in dated if t.due_at and end_today < t.due_at <= now + timedelta(days=7)
        ][:10],
        suggested_tasks=sum(1 for t in tasks if t.status == "suggested"),
        open_tasks=len(tasks),
        active_applications=sum(1 for a in jobs_all if a.status not in ("rejected", "withdrawn")),
        upcoming_interviews=[
            job_out(a) for a in jobs_all if a.next_interview_at and a.next_interview_at >= now
        ][:5],
        pending_approvals=int(pending),
        unread_count=int(unread),
        ai_enabled=bool(access and access.settings.ai_configured and prefs.ai_enabled),
    )


# --- preferences, sender rules, capabilities ---


def _prefs_out(p: UserPreferences) -> PreferencesOut:
    return PreferencesOut(**{name: getattr(p, name) for name in PreferencesOut.model_fields})


@router.get("/preferences", response_model=PreferencesOut, tags=["settings"])
async def get_preferences(auth: CurrentAuthDep, session: SessionDep) -> PreferencesOut:
    return _prefs_out(await intel.get_preferences(session, auth.user.id))


@router.patch("/preferences", response_model=PreferencesOut, tags=["settings"])
async def update_preferences(
    body: PreferencesIn, auth: CurrentAuthDep, session: SessionDep
) -> PreferencesOut:
    return _prefs_out(
        await intel.update_preferences(session, auth.user.id, **body.model_dump(exclude_none=True))
    )


@router.get("/sender-rules", response_model=list[SenderRuleOut], tags=["settings"])
async def list_sender_rules(auth: CurrentAuthDep, session: SessionDep) -> list[SenderRuleOut]:
    return [
        SenderRuleOut(id=r.id, pattern=r.pattern, effect=r.effect)
        for r in await intel.list_sender_rules(session, auth.user.id)
    ]


@router.post("/sender-rules", response_model=SenderRuleOut, status_code=201, tags=["settings"])
async def add_sender_rule(
    body: SenderRuleIn, auth: CurrentAuthDep, session: SessionDep
) -> SenderRuleOut:
    rule = await intel.upsert_sender_rule(session, auth.user.id, body.pattern, body.effect)
    return SenderRuleOut(id=rule.id, pattern=rule.pattern, effect=rule.effect)


@router.delete("/sender-rules/{rule_id}", status_code=204, tags=["settings"])
async def delete_sender_rule(
    rule_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep
) -> Response:
    if not await intel.delete_sender_rule(session, auth.user.id, rule_id):
        raise NotFoundError("Rule not found")
    return Response(status_code=204)


@router.get("/capabilities", response_model=Capabilities, tags=["settings"])
async def capabilities(
    auth: CurrentAuthDep, session: SessionDep, access: AccessDep
) -> Capabilities:
    scopes: set[str] = set()
    for account in await accounts.list_for_user(session, auth.user.id):
        if isinstance(account, ConnectedAccount):
            scopes |= set(account.granted_scopes)
    ai = bool(access and access.settings.ai_configured)
    return Capabilities(
        google=access is not None,
        ai=ai,
        ai_model=access.settings.active_llm_model if ai and access else None,
        can_create_drafts="https://www.googleapis.com/auth/gmail.compose" in scopes,
        can_create_events="https://www.googleapis.com/auth/calendar.events" in scopes,
        can_manage_inbox="https://www.googleapis.com/auth/gmail.modify" in scopes,
    )
