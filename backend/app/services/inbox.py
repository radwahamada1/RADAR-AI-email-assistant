"""Inbox actions on Gmail (bulk actions, approved suggestions, cleanup) — gmail.modify only.

- Gmail first, local mirror second: the local labels change only after Gmail accepted the change,
  so RADAR never shows a state Gmail does not have. Incremental sync later confirms it.
- Trash, never delete: ``messages.trash`` is recoverable (Gmail keeps Trash ~30 days) and undone
  with ``untrash``. There is no code path to permanent deletion.
- Every change is audited with counts (no subjects or content).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ScopeRequiredError
from app.integrations.gmail.client import GmailError, GmailNotFoundError
from app.integrations.google_oauth.client import GMAIL_MODIFY
from app.models import CalendarEntry, ConnectedAccount, Email, Task
from app.repositories import account_repository as accounts
from app.repositories import audit_repository as audit
from app.repositories.audit_repository import Actor
from app.services.google_access import AccountReauthRequired, GoogleAccess

BulkAction = Literal[
    "mark_read",
    "mark_unread",
    "mark_important",
    "mark_not_important",
    "archive",
    "move_to_inbox",
    "trash",
    "untrash",
    "add_label",
    "remove_label",
    "dismiss_suggestions",
]
MAX_BULK = 1000

# label changes per action: (add, remove)
_LABEL_CHANGES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "mark_read": ((), ("UNREAD",)),
    "mark_unread": (("UNREAD",), ()),
    "mark_important": (("IMPORTANT",), ()),
    "mark_not_important": ((), ("IMPORTANT",)),
    "archive": ((), ("INBOX",)),
    "move_to_inbox": (("INBOX",), ()),
}


class InboxPermissionError(ScopeRequiredError):
    def __init__(self) -> None:
        super().__init__(
            "Allow RADAR to manage your inbox (Settings → Inbox actions) "
            "to change emails in Gmail.",
            scope_profile="manage",
        )


@dataclass
class BulkResult:
    requested: int = 0
    applied: int = 0
    failed: int = 0
    skipped: int = 0
    gmail_ids: list[str] = field(default_factory=list)


def can_manage(account: ConnectedAccount) -> bool:
    return GMAIL_MODIFY in (account.granted_scopes or [])


class InboxService:
    def __init__(self, session: AsyncSession, access: GoogleAccess | None) -> None:
        self.session = session
        self.access = access

    async def _emails(self, user_id: uuid.UUID, ids: list[uuid.UUID]) -> list[Email]:
        if not ids:
            return []
        rows = await self.session.execute(
            select(Email).where(Email.user_id == user_id, Email.id.in_(ids[:MAX_BULK]))
        )
        return list(rows.scalars())

    async def apply(
        self,
        user_id: uuid.UUID,
        email_ids: list[uuid.UUID],
        action: BulkAction,
        *,
        label: str | None = None,
        actor: Actor = "user",
    ) -> BulkResult:
        found = await self._emails(user_id, email_ids)
        result = BulkResult(requested=len(email_ids), skipped=len(email_ids) - len(found))
        if action == "dismiss_suggestions":
            result.applied = await self._dismiss_suggestions(user_id, [e.id for e in found])
            await self._audit(user_id, action, result, actor)
            return result
        if self.access is None:
            raise AppError("Google is not configured")
        by_account: dict[uuid.UUID, list[Email]] = defaultdict(list)
        for e in found:
            by_account[e.connected_account_id].append(e)
        for account_id, items in by_account.items():
            account = await accounts.get_for_user(self.session, user_id, account_id)
            if account is None or account.status != "active":
                result.failed += len(items)
                continue
            if not can_manage(account):
                raise InboxPermissionError()
            await self._apply_account(account, items, action, label, result)
        await self._audit(user_id, action, result, actor)
        return result

    async def _apply_account(
        self,
        account: ConnectedAccount,
        items: list[Email],
        action: str,
        label: str | None,
        result: BulkResult,
    ) -> None:
        assert self.access is not None
        gmail = self.access.gmail(self.session, account.id)
        try:
            if action in _LABEL_CHANGES or action in ("add_label", "remove_label"):
                if action in _LABEL_CHANGES:
                    add, remove = _LABEL_CHANGES[action]
                else:
                    label_id = await self._label_id(account, label, create=action == "add_label")
                    if label_id is None:
                        result.skipped += len(items)
                        return
                    add, remove = ((label_id,), ()) if action == "add_label" else ((), (label_id,))
                await gmail.batch_modify(
                    [e.gmail_message_id for e in items], add=add, remove=remove
                )
                for e in items:
                    labels = [x for x in e.gmail_label_ids if x not in remove]
                    labels += [x for x in add if x not in labels]
                    await self._set_labels(e, labels)
                result.applied += len(items)
                result.gmail_ids += [e.gmail_message_id for e in items]
                return
            for e in items:  # trash / untrash: per message, recoverable
                try:
                    if action == "trash":
                        await gmail.trash(e.gmail_message_id)
                        labels = [x for x in e.gmail_label_ids if x != "INBOX"] + ["TRASH"]
                    else:
                        await gmail.untrash(e.gmail_message_id)
                        labels = [x for x in e.gmail_label_ids if x != "TRASH"] + ["INBOX"]
                except GmailNotFoundError:
                    result.skipped += 1
                    continue
                except GmailError:
                    result.failed += 1
                    continue
                await self._set_labels(e, labels)
                result.applied += 1
                result.gmail_ids.append(e.gmail_message_id)
        except AccountReauthRequired:
            await accounts.update_account(self.session, account.id, status="reauth_required")
            result.failed += len(items)
        except GmailError as exc:
            if exc.status == 403:
                raise InboxPermissionError() from exc
            result.failed += len(items)

    async def untrash_gmail_ids(
        self, user_id: uuid.UUID, account_id: uuid.UUID, gmail_ids: list[str]
    ) -> BulkResult:
        """Undo for cleanup runs: restore exactly the listed messages."""
        rows = await self.session.execute(
            select(Email.id).where(
                Email.user_id == user_id,
                Email.connected_account_id == account_id,
                Email.gmail_message_id.in_(gmail_ids),
            )
        )
        ids = list(rows.scalars())
        result = await self.apply(user_id, ids, "untrash", actor="user")
        missing = len(gmail_ids) - len(ids)
        if missing and self.access is not None:
            # Rows can be gone locally (sync removed them) while Gmail still has them in Trash.
            gmail = self.access.gmail(self.session, account_id)
            known = set(result.gmail_ids)
            for gid in gmail_ids:
                if gid in known:
                    continue
                try:
                    await gmail.untrash(gid)
                    result.applied += 1
                except GmailError:
                    result.failed += 1
        return result

    async def _set_labels(self, e: Email, labels: list[str]) -> None:
        e.gmail_label_ids = labels
        e.is_unread = "UNREAD" in labels
        e.updated_at = datetime.now(UTC)

    async def _label_id(
        self, account: ConnectedAccount, name: str | None, *, create: bool
    ) -> str | None:
        assert self.access is not None
        if not name or not name.strip():
            raise AppError("A label name is required")
        name = name.strip()[:100]
        gmail = self.access.gmail(self.session, account.id)
        for lab in await gmail.list_labels():
            if str(lab.get("name", "")).lower() == name.lower():
                return str(lab["id"])
        if not create:
            return None
        created = await gmail.create_label(name)
        return str(created.get("id")) if created.get("id") else None

    async def _dismiss_suggestions(self, user_id: uuid.UUID, ids: list[uuid.UUID]) -> int:
        if not ids:
            return 0
        tasks = await self.session.execute(
            update(Task)
            .where(
                Task.user_id == user_id, Task.source_email_id.in_(ids), Task.status == "suggested"
            )
            .values(status="dismissed", user_edited=True)
        )
        events = await self.session.execute(
            update(CalendarEntry)
            .where(
                CalendarEntry.user_id == user_id,
                CalendarEntry.source_email_id.in_(ids),
                CalendarEntry.status == "suggested",
            )
            .values(status="dismissed", user_edited=True)
        )
        return int(getattr(tasks, "rowcount", 0) or 0) + int(getattr(events, "rowcount", 0) or 0)

    async def _audit(self, user_id: uuid.UUID, action: str, r: BulkResult, actor: Actor) -> None:
        await audit.record(
            self.session,
            user_id=user_id,
            actor=actor,
            event_type=f"inbox.{action}",
            target_type="emails",
            target_id=None,
            details={"requested": r.requested, "applied": r.applied, "failed": r.failed},
        )
