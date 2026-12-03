"""Action proposals (created by the agent) and their execution (only after user approval).

Contract (docs/AGENT_DESIGN.md §5):
- A proposal freezes fully-resolved arguments (recipients and thread are derived server-side, not
  chosen by the model) and stores SHA-256(canonical JSON) of them.
- Approval must present that hash, so the user approves exactly what was shown.
- Execution reads arguments from the database, never from the model; the result is verified
  by reading the created object back from Google; everything is audited.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ScopeRequiredError
from app.integrations.gmail.client import GmailError
from app.integrations.google_oauth.client import CALENDAR_EVENTS, GMAIL_COMPOSE, GMAIL_MODIFY
from app.models import ActionProposal, ConnectedAccount, Email
from app.repositories import account_repository as accounts
from app.repositories import audit_repository as audit
from app.repositories import email_repository as emails
from app.services.google_access import AccountReauthRequired, GoogleAccess

REQUIRED_SCOPE = {
    "create_draft": GMAIL_COMPOSE,
    "create_calendar_event": CALENDAR_EVENTS,
    "trash_emails": GMAIL_MODIFY,
    "archive_emails": GMAIL_MODIFY,
}
INBOX_ACTIONS = {"trash_emails": "trash", "archive_emails": "archive"}


class ProposalError(AppError):
    status, code, title = 409, "proposal_invalid", "This action can no longer be approved"


def args_hash(args: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(args, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _one_line(value: str) -> str:
    """Header-safe text: untrusted subjects must not inject CR/LF into the draft's headers."""
    return " ".join(value.replace("\r", " ").replace("\n", " ").split())


def _span(start: datetime, end: datetime) -> str:
    s, e = start.astimezone(UTC), end.astimezone(UTC)
    return f"{s:%a %d %b %H:%M}-{e:%H:%M} UTC"


def _now() -> datetime:
    return datetime.now(UTC)


class ActionService:
    def __init__(
        self, session: AsyncSession, settings: Settings, access: GoogleAccess | None
    ) -> None:
        self.session = session
        self.settings = settings
        self.access = access

    async def _account(self, user_id: uuid.UUID) -> ConnectedAccount | None:
        rows = await accounts.list_for_user(self.session, user_id)
        return next((a for a in rows if a.status == "active"), None)

    async def _store(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        action_type: str,
        args: dict[str, Any],
        summary: str,
        consequences: list[str],
        warnings: list[str],
    ) -> ActionProposal:
        proposal = ActionProposal(
            user_id=user_id,
            conversation_id=conversation_id,
            action_type=action_type,
            frozen_args=args,
            args_hash=args_hash(args),
            summary=summary,
            consequences=consequences,
            warnings=warnings,
            status="pending",
            expires_at=_now() + timedelta(seconds=self.settings.proposal_ttl_s),
        )
        self.session.add(proposal)
        await self.session.flush()
        return proposal

    # --- proposals (called by agent tools) -------------------------------------------------

    async def propose_draft_reply(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID | None, email_id: uuid.UUID, body: str
    ) -> ActionProposal:
        original = await emails.get_for_user(self.session, user_id, email_id)
        if original is None or not original.from_address:
            raise NotFoundError("Email not found")
        account = await accounts.get_for_user(self.session, user_id, original.connected_account_id)
        subject = _one_line(original.subject or "")
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}".strip()
        thread_gmail_id = await self._gmail_thread_id(original)
        args = {
            "account_id": str(original.connected_account_id),
            "from": account.email if account else None,
            "to": original.from_address,  # derived from the email, never chosen by the model
            "subject": subject[:300],
            "body": body[:10_000],
            "in_reply_to": original.rfc822_message_id,
            "thread_id": thread_gmail_id,
            "email_id": str(original.id),
        }
        return await self._store(
            user_id,
            conversation_id,
            "create_draft",
            args,
            summary=f"Draft reply to {original.from_address}: {subject}",
            consequences=[
                f"Saves a draft reply to {original.from_address} in your Gmail Drafts.",
                "Nothing is sent. You can edit and send it yourself from Gmail.",
            ],
            warnings=[],
        )

    async def propose_calendar_event(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        *,
        title: str,
        start: datetime,
        end: datetime,
        description: str | None,
        attendees: list[str],
        source_email_id: uuid.UUID | None,
    ) -> ActionProposal:
        if end <= start or end - start > timedelta(days=14):
            raise AppError("Invalid event time range")
        account = await self._account(user_id)
        if account is None:
            raise NotFoundError("No connected account")
        attendees = sorted({a.strip().lower() for a in attendees if "@" in a})[:20]
        args = {
            "account_id": str(account.id),
            "title": _one_line(title)[:200],
            "start": start.isoformat(),
            "end": end.isoformat(),
            "description": (description or "")[:2000],
            "attendees": attendees,
            "source_email_id": str(source_email_id) if source_email_id else None,
        }
        warnings = (
            [f"Google will email an invitation to: {', '.join(attendees)}."] if attendees else []
        )
        return await self._store(
            user_id,
            conversation_id,
            "create_calendar_event",
            args,
            summary=f"Calendar event: {title} ({_span(start, end)})",
            consequences=["Adds the event to your primary Google Calendar."]
            + (
                ["Attendees receive an invitation email."]
                if attendees
                else ["No invitations are sent."]
            ),
            warnings=warnings,
        )

    async def _gmail_thread_id(self, email: Email) -> str | None:
        from app.models import EmailThread

        thread = await self.session.get(EmailThread, email.thread_id)
        return thread.gmail_thread_id if thread else None

    # --- review & execution -----------------------------------------------------------------

    async def list_pending(self, user_id: uuid.UUID) -> list[ActionProposal]:
        await self._expire_old(user_id)
        rows = await self.session.execute(
            select(ActionProposal)
            .where(ActionProposal.user_id == user_id, ActionProposal.status == "pending")
            .order_by(ActionProposal.created_at.desc())
        )
        return list(rows.scalars())

    async def get(
        self, user_id: uuid.UUID, proposal_id: uuid.UUID, *, lock: bool = False
    ) -> ActionProposal:
        stmt = select(ActionProposal).where(
            ActionProposal.id == proposal_id, ActionProposal.user_id == user_id
        )
        if lock:  # serialise concurrent approve/reject of the same proposal
            stmt = stmt.with_for_update()
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Proposal not found")
        return row

    async def _expire_old(self, user_id: uuid.UUID) -> None:
        rows = await self.session.execute(
            select(ActionProposal).where(
                ActionProposal.user_id == user_id,
                ActionProposal.status == "pending",
                ActionProposal.expires_at <= _now(),
            )
        )
        for p in rows.scalars():
            p.status = "expired"

    async def reject(self, user_id: uuid.UUID, proposal_id: uuid.UUID) -> ActionProposal:
        p = await self.get(user_id, proposal_id, lock=True)
        if p.status != "pending":
            raise ProposalError()
        p.status, p.decided_at = "rejected", _now()
        await audit.record(
            self.session,
            user_id=user_id,
            actor="user",
            event_type="action.rejected",
            target_type="action_proposal",
            target_id=str(p.id),
            details={"type": p.action_type},
        )
        return p

    async def approve(
        self, user_id: uuid.UUID, proposal_id: uuid.UUID, presented_hash: str
    ) -> ActionProposal:
        p = await self.get(user_id, proposal_id, lock=True)
        if p.status != "pending":
            raise ProposalError(f"Proposal is {p.status}")
        if p.expires_at <= _now():
            p.status = "expired"
            raise ProposalError("Proposal expired; ask the assistant again")
        if presented_hash != p.args_hash or args_hash(p.frozen_args) != p.args_hash:
            raise ProposalError("The approved content does not match the proposal")
        if self.access is None:
            raise ProposalError("Google is not configured")
        account = await accounts.get_for_user(
            self.session, user_id, uuid.UUID(p.frozen_args["account_id"])
        )
        if account is None or account.status != "active":
            raise ProposalError("The Google account is not connected")
        if REQUIRED_SCOPE[p.action_type] not in account.granted_scopes:
            if p.action_type in INBOX_ACTIONS:
                raise ScopeRequiredError(
                    "Allow RADAR to manage your inbox (Settings → Inbox actions) first.",
                    scope_profile="manage",
                )
            raise ScopeRequiredError(
                "Enable assistant actions in Settings to allow drafts and calendar events.",
                scope_profile="assistant",
            )
        p.decided_at = _now()
        try:
            p.result = await self._execute(account, p)
            p.status, p.executed_at = "executed", _now()
        except (GmailError, AccountReauthRequired) as exc:
            p.status, p.error = "failed", type(exc).__name__
        await audit.record(
            self.session,
            user_id=user_id,
            actor="user",
            event_type=f"action.{p.status}",
            target_type="action_proposal",
            target_id=str(p.id),
            details={"type": p.action_type, "result_id": (p.result or {}).get("id")},
        )
        return p

    async def _execute(self, account: ConnectedAccount, p: ActionProposal) -> dict[str, Any]:
        assert self.access is not None
        a = p.frozen_args
        if p.action_type in INBOX_ACTIONS:
            from app.services.inbox import InboxService
            from app.services.triage import still_eligible

            frozen = [uuid.UUID(i) for i in a["email_ids"]]
            # Mail may have changed since the suggestion (starred, deadline found, priority
            # raised): act only on emails that still qualify. Never more than approved.
            ids = await still_eligible(self.session, p.user_id, frozen)
            result = await InboxService(self.session, self.access).apply(
                p.user_id,
                ids,
                INBOX_ACTIONS[p.action_type],  # type: ignore[arg-type]
                actor="user",
            )
            return {
                "id": None,
                "kind": INBOX_ACTIONS[p.action_type],
                "applied": result.applied,
                "failed": result.failed,
                "skipped_changed": len(frozen) - len(ids),
                "link": "https://mail.google.com/mail/u/0/#all",
            }
        if p.action_type == "create_draft":
            msg = EmailMessage()
            msg["To"] = a["to"]
            if a.get("from"):
                msg["From"] = formataddr(("", a["from"]))
            msg["Subject"] = a["subject"]
            if a.get("in_reply_to"):
                msg["In-Reply-To"] = a["in_reply_to"]
                msg["References"] = a["in_reply_to"]
            msg["Message-ID"] = make_msgid(domain="radar.local")
            msg.set_content(a["body"])
            gmail = self.access.gmail(self.session, account.id)
            draft = await gmail.create_draft(msg.as_bytes(), a.get("thread_id"))
            verified = await gmail.get_draft(str(draft["id"]))  # read back: verification
            return {
                "id": verified.get("id"),
                "kind": "draft",
                "link": "https://mail.google.com/mail/u/0/#drafts",
            }
        calendar = self.access.calendar(self.session, account.id)
        event = await calendar.create_event(
            {
                "summary": a["title"],
                "description": a["description"],
                "start": {"dateTime": a["start"]},
                "end": {"dateTime": a["end"]},
                "attendees": [{"email": e} for e in a["attendees"]],
            },
            notify_attendees=bool(a["attendees"]),
        )
        verified = await calendar.get_event(str(event["id"]))
        return {"id": verified.get("id"), "kind": "event", "link": verified.get("htmlLink")}
