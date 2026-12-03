"""Read access to synced email for the signed-in user.

Lists come from the database (metadata only). The detail view fetches the body live from Gmail
and returns visible text only (HTML is never sent to the client); nothing is stored.
"""

from __future__ import annotations

import base64
import binascii
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError, ReauthRequiredError, UpstreamError
from app.integrations.gmail.client import GmailAuthError, GmailError, GmailNotFoundError
from app.integrations.gmail.parser import parse_message
from app.models import Email, EmailThread
from app.repositories import account_repository as accounts
from app.repositories import email_repository as emails
from app.services.google_access import AccountReauthRequired, GoogleAccess

MAX_DETAIL_TEXT = 20_000


def encode_cursor(email: Email) -> str:
    raw = f"{email.internal_date.isoformat()}|{email.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        when, _, ident = raw.partition("|")
        return datetime.fromisoformat(when), uuid.UUID(ident)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise AppError("Invalid cursor") from exc


@dataclass(frozen=True, slots=True)
class EmailDetail:
    email: Email
    text: str
    truncated: bool


class EmailService:
    def __init__(self, session: AsyncSession, access: GoogleAccess | None) -> None:
        self.session = session
        self.access = access

    async def list_page(
        self,
        user_id: uuid.UUID,
        *,
        limit: int,
        cursor: str | None,
        unread_only: bool,
        category: str | None = None,
        priority_levels: list[str] | None = None,
        action_required: bool = False,
        urgent: bool = False,
        gmail_category: str | None = None,
        important: bool = False,
    ) -> tuple[list[Email], str | None]:
        before = decode_cursor(cursor) if cursor else None
        rows = await emails.list_for_user(
            self.session,
            user_id,
            limit=limit + 1,
            before=before,
            unread_only=unread_only,
            category=category,
            priority_levels=priority_levels,
            action_required=action_required,
            urgent=urgent,
            gmail_category=gmail_category,
            important=important,
        )
        next_cursor = encode_cursor(rows[limit - 1]) if len(rows) > limit else None
        return rows[:limit], next_cursor

    async def detail(self, user_id: uuid.UUID, email_id: uuid.UUID) -> EmailDetail:
        email = await emails.get_for_user(self.session, user_id, email_id)
        if email is None:
            raise NotFoundError("Email not found")
        if self.access is None:
            return EmailDetail(email, "", False)
        gmail = self.access.gmail(self.session, email.connected_account_id)
        try:
            resource = await gmail.get_message(email.gmail_message_id)
        except GmailNotFoundError as exc:
            raise NotFoundError("This email no longer exists in Gmail") from exc
        except (AccountReauthRequired, GmailAuthError) as exc:
            # D2: flag the account so sync pauses and the UI asks to reconnect. Committed before
            # raising because the request transaction is rolled back on error.
            await accounts.update_account(
                self.session, email.connected_account_id, status="reauth_required"
            )
            await self.session.commit()
            raise ReauthRequiredError("Reconnect your Google account to view this email") from exc
        except GmailError as exc:
            raise UpstreamError() from exc
        text = parse_message(resource).text
        return EmailDetail(email, text[:MAX_DETAIL_TEXT], len(text) > MAX_DETAIL_TEXT)

    async def thread(
        self, user_id: uuid.UUID, thread_id: uuid.UUID
    ) -> tuple[EmailThread, list[Email]]:
        found = await emails.get_thread_for_user(self.session, user_id, thread_id)
        if found is None:
            raise NotFoundError("Thread not found")
        return found
