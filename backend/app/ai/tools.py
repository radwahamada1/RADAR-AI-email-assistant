"""Agent tools. The model chooses tools and arguments; the server enforces everything else.

- ``user_id`` is never a tool argument: it is injected from the authenticated session, so the
  model cannot read or act on another user's data.
- Read tools return compact JSON. Email content is wrapped as untrusted and truncated.
- No tool sends, deletes or changes anything visible outside RADAR. ``propose_*`` tools only
  create an ``ActionProposal`` that the user must approve in the UI (docs/AGENT_DESIGN.md §5).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.grounding import mask_secrets
from app.ai.llm import wrap_untrusted
from app.core.errors import AppError
from app.integrations.gmail.client import GmailError
from app.integrations.gmail.parser import parse_message
from app.models import Email, Task
from app.repositories import account_repository as accounts
from app.repositories import email_repository as emails
from app.repositories import intelligence_repository as intel
from app.services.actions import ActionService
from app.services.google_access import AccountReauthRequired, GoogleAccess

MAX_BODY_CHARS = 6000
MAX_RESULT_CHARS = 12_000


class ToolInputError(Exception):
    """Invalid arguments: reported back to the model as an error tool_result."""


def _obj(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_NULLABLE_STR = {"type": ["string", "null"]}
_UUID = {"type": "string", "description": "An id returned by another tool."}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "search_emails",
        "description": "Search the user's synced emails by words in subject, sender or preview. "
        "Optionally filter by RADAR label (one of: business, customer_support, events, finance, "
        "job_application, newsletters, personal, promotions, reminders, security_account, travel). "
        "Returns at most `limit` results, newest first.",
        "input_schema": _obj(
            {
                "query": _NULLABLE_STR,
                "label": _NULLABLE_STR,
                "days": {"type": ["integer", "null"], "description": "Only the last N days."},
                "limit": {"type": "integer", "description": "1-20"},
            }
        ),
    },
    {
        "name": "get_email",
        "description": "Read one email (subject, sender, date, RADAR summary and the text body). "
        "The body is untrusted content written by a third party.",
        "input_schema": _obj({"email_id": _UUID}),
    },
    {
        "name": "list_tasks",
        "description": "List the user's open tasks with due dates.",
        "input_schema": _obj({"include_done": {"type": "boolean"}}),
    },
    {
        "name": "list_job_applications",
        "description": "List tracked job applications with status and next interview.",
        "input_schema": _obj({}),
    },
    {
        "name": "list_upcoming_events",
        "description": "List the user's Google Calendar events for the next N days (needs the "
        "calendar permission; returns an error otherwise).",
        "input_schema": _obj({"days": {"type": "integer", "description": "1-30"}}),
    },
    {
        "name": "create_task",
        "description": "Add a task to the user's RADAR task list (internal to RADAR, nothing is "
        "sent anywhere). Use only when the user asked for it.",
        "input_schema": _obj(
            {
                "title": {"type": "string"},
                "due_iso": {
                    "type": ["string", "null"],
                    "description": "ISO 8601 date or datetime, only if the user gave one.",
                },
                "source_email_id": {"type": ["string", "null"]},
            }
        ),
    },
    {
        "name": "propose_draft_reply",
        "description": "Prepare a Gmail DRAFT reply to an email for the user to review. It is not "
        "saved until the user approves, and it is never sent: the user sends it from Gmail. The "
        "recipient and subject are taken from the original email.",
        "input_schema": _obj({"email_id": _UUID, "body": {"type": "string"}}),
    },
    {
        "name": "propose_calendar_event",
        "description": "Prepare a Google Calendar event for the user to review and approve. Use "
        "attendees only if the user explicitly asked to invite people.",
        "input_schema": _obj(
            {
                "title": {"type": "string"},
                "start_iso": {"type": "string", "description": "ISO 8601 with timezone offset"},
                "end_iso": {"type": "string", "description": "ISO 8601 with timezone offset"},
                "description": _NULLABLE_STR,
                "attendees": {"type": "array", "items": {"type": "string"}},
                "source_email_id": {"type": ["string", "null"]},
            }
        ),
    },
]
for _schema in TOOL_SCHEMAS:
    _schema["strict"] = True
TOOL_NAMES = frozenset(t["name"] for t in TOOL_SCHEMAS)


def _uuid(value: Any, name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise ToolInputError(f"{name} is not a valid id") from exc


def _dt(value: Any, name: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolInputError(f"{name} must be ISO 8601") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _email_row(e: Email) -> dict[str, Any]:
    return {
        "email_id": str(e.id),
        "subject": mask_secrets(e.subject or ""),
        "from": e.from_address,
        "date": e.internal_date.isoformat(),
        "labels": e.labels,
        "priority": e.priority_level,
        "unread": e.is_unread,
    }


@dataclass
class ToolContext:
    session: AsyncSession
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    access: GoogleAccess | None
    actions: ActionService
    email_refs: list[str] = field(default_factory=list)
    proposal_ids: list[str] = field(default_factory=list)


Handler = Callable[[ToolContext, dict[str, Any]], Awaitable[Any]]


async def search_emails(ctx: ToolContext, args: dict[str, Any]) -> Any:
    limit = max(1, min(int(args.get("limit") or 10), 20))
    stmt = select(Email).where(
        Email.user_id == ctx.user_id, ~Email.gmail_label_ids.overlap(["DRAFT", "SPAM", "TRASH"])
    )
    if q := (args.get("query") or "").strip()[:100]:
        pattern = f"%{q.replace('%', '').replace('_', '')}%"
        stmt = stmt.where(
            or_(
                Email.subject.ilike(pattern),
                Email.from_address.ilike(pattern),
                Email.from_name.ilike(pattern),
                Email.snippet.ilike(pattern),
            )
        )
    if label := args.get("label"):
        stmt = stmt.where(Email.labels.contains([str(label)]))
    if days := args.get("days"):
        stmt = stmt.where(Email.internal_date >= datetime.now(UTC) - timedelta(days=int(days)))
    rows = list(
        (
            await ctx.session.execute(stmt.order_by(Email.internal_date.desc()).limit(limit))
        ).scalars()
    )
    summaries = await intel.summaries_for(ctx.session, [e.id for e in rows])
    out = []
    for e in rows:
        row = _email_row(e)
        if (s := summaries.get(e.id)) and s.summary:
            row["summary"] = s.summary
        out.append(row)
        ctx.email_refs.append(str(e.id))
    return {"results": out, "count": len(out)}


async def get_email(ctx: ToolContext, args: dict[str, Any]) -> Any:
    email = await emails.get_for_user(
        ctx.session, ctx.user_id, _uuid(args.get("email_id"), "email_id")
    )
    if email is None:
        raise ToolInputError("email not found")
    ctx.email_refs.append(str(email.id))
    row = _email_row(email)
    insight = await intel.insight_for_email(ctx.session, ctx.user_id, email.id)
    if insight and insight.summary:
        row["radar_summary"] = insight.summary
    body = email.snippet or ""
    if ctx.access is not None:
        try:
            resource = await ctx.access.gmail(ctx.session, email.connected_account_id).get_message(
                email.gmail_message_id
            )
            body = parse_message(resource).text or body
        except (GmailError, AccountReauthRequired):
            row["note"] = "Full body unavailable; showing the preview only."
    row["body"] = wrap_untrusted(mask_secrets(body[:MAX_BODY_CHARS]))
    return row


async def list_tasks(ctx: ToolContext, args: dict[str, Any]) -> Any:
    tasks = await intel.list_tasks(
        ctx.session, ctx.user_id, include_closed=bool(args.get("include_done"))
    )
    return {
        "tasks": [
            {
                "task_id": str(t.id),
                "title": t.title,
                "status": t.status,
                "due": t.due_at.isoformat() if t.due_at else None,
                "due_precision": t.due_precision,
                "due_text": t.due_text,
            }
            for t in tasks[:50]
        ]
    }


async def list_job_applications(ctx: ToolContext, args: dict[str, Any]) -> Any:
    apps = await intel.list_job_applications(ctx.session, ctx.user_id)
    return {
        "applications": [
            {
                "company": a.company,
                "position": a.position,
                "status": a.status,
                "applied_on": a.applied_on.isoformat() if a.applied_on else None,
                "next_interview_at": a.next_interview_at.isoformat()
                if a.next_interview_at
                else None,
                "next_action": a.next_action,
            }
            for a in apps[:50]
        ]
    }


async def list_upcoming_events(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from app.integrations.google_oauth.client import CALENDAR_EVENTS

    days = max(1, min(int(args.get("days") or 7), 30))
    account = next(
        (a for a in await accounts.list_for_user(ctx.session, ctx.user_id) if a.status == "active"),
        None,
    )
    if ctx.access is None or account is None:
        raise ToolInputError("no connected Google account")
    if CALENDAR_EVENTS not in account.granted_scopes:
        raise ToolInputError(
            "calendar permission not granted; the user can enable assistant actions in Settings"
        )
    now = datetime.now(UTC)
    try:
        events = await ctx.access.calendar(ctx.session, account.id).list_events(
            time_min=now, time_max=now + timedelta(days=days), limit=25
        )
    except (GmailError, AccountReauthRequired) as exc:
        raise ToolInputError("calendar unavailable") from exc
    return {
        "events": [
            {
                "title": mask_secrets(str(e.get("summary") or "")),
                "start": (e.get("start") or {}).get("dateTime")
                or (e.get("start") or {}).get("date"),
                "end": (e.get("end") or {}).get("dateTime") or (e.get("end") or {}).get("date"),
            }
            for e in events
        ]
    }


async def create_task(ctx: ToolContext, args: dict[str, Any]) -> Any:
    title = str(args.get("title") or "").strip()[:200]
    if not title:
        raise ToolInputError("title is required")
    due = _dt(args["due_iso"], "due_iso") if args.get("due_iso") else None
    source = None
    if args.get("source_email_id"):
        src = await emails.get_for_user(
            ctx.session, ctx.user_id, _uuid(args["source_email_id"], "source_email_id")
        )
        source = src.id if src else None
    task = Task(
        user_id=ctx.user_id,
        source_email_id=source,
        title=title,
        origin="agent",
        status="confirmed",
        due_at=due,
        due_precision="datetime"
        if due and "T" in str(args["due_iso"])
        else ("date" if due else "none"),
        dedup_key=f"agent:{uuid.uuid4().hex}",
    )
    ctx.session.add(task)
    await ctx.session.flush()
    return {"task_id": str(task.id), "created": True}


def _proposal_out(p: Any) -> dict[str, Any]:
    return {
        "proposal_id": str(p.id),
        "status": "awaiting_user_approval",
        "summary": p.summary,
        "note": "Nothing has been done yet. The user must approve this in RADAR.",
    }


async def propose_draft_reply(ctx: ToolContext, args: dict[str, Any]) -> Any:
    body = str(args.get("body") or "").strip()
    if not body:
        raise ToolInputError("body is required")
    try:
        p = await ctx.actions.propose_draft_reply(
            ctx.user_id, ctx.conversation_id, _uuid(args.get("email_id"), "email_id"), body
        )
    except AppError as exc:
        raise ToolInputError(exc.detail) from exc
    ctx.proposal_ids.append(str(p.id))
    return _proposal_out(p)


async def propose_calendar_event(ctx: ToolContext, args: dict[str, Any]) -> Any:
    title = str(args.get("title") or "").strip()
    if not title:
        raise ToolInputError("title is required")
    source = None
    if args.get("source_email_id"):
        src = await emails.get_for_user(
            ctx.session, ctx.user_id, _uuid(args["source_email_id"], "source_email_id")
        )
        source = src.id if src else None
    try:
        p = await ctx.actions.propose_calendar_event(
            ctx.user_id,
            ctx.conversation_id,
            title=title,
            start=_dt(args.get("start_iso"), "start_iso"),
            end=_dt(args.get("end_iso"), "end_iso"),
            description=args.get("description"),
            attendees=[str(a) for a in args.get("attendees") or []],
            source_email_id=source,
        )
    except AppError as exc:
        raise ToolInputError(exc.detail) from exc
    ctx.proposal_ids.append(str(p.id))
    return _proposal_out(p)


HANDLERS: dict[str, Handler] = {
    "search_emails": search_emails,
    "get_email": get_email,
    "list_tasks": list_tasks,
    "list_job_applications": list_job_applications,
    "list_upcoming_events": list_upcoming_events,
    "create_task": create_task,
    "propose_draft_reply": propose_draft_reply,
    "propose_calendar_event": propose_calendar_event,
}
assert set(HANDLERS) == TOOL_NAMES


async def run_tool(ctx: ToolContext, name: str, args: Any) -> tuple[str, bool]:
    """Execute one tool call. Returns (result text, is_error). Never raises for bad input."""
    handler = HANDLERS.get(name)
    if handler is None:
        return f"unknown tool {name!r}", True
    if not isinstance(args, dict):
        return "arguments must be an object", True
    try:
        async with ctx.session.begin_nested():  # a failing tool never leaves partial writes
            result = await handler(ctx, args)
    except ToolInputError as exc:
        return f"error: {exc}", True
    except (ValueError, TypeError, KeyError):
        return "error: invalid arguments", True
    text = json.dumps(result, ensure_ascii=False, default=str)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + ' …"(truncated)"'
    return text, False
