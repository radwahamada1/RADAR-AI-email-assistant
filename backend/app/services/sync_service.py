"""Gmail synchronization: initial (bounded window, paged) and incremental (history-based).

Correctness rules:
- The history cursor is captured from ``users.getProfile`` *before* listing messages during
  initial sync, so nothing that arrives mid-sync is missed (replays are harmless: upserts are
  idempotent per account + Gmail id).
- Incremental syncs run only once the initial sync completed, and jobs for one account are
  serialized with a row lock.
- An expired history cursor (HTTP 404) triggers a bounded resync of the sync window.
- Drafts, spam and trash are not stored; messages moved there are removed locally.
- Email bodies are parsed in memory and discarded; only metadata and a content hash persist.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLMGateway
from app.core.config import Settings
from app.core.logging import get_logger
from app.integrations.gmail.client import GmailClient, GmailNotFoundError, HistoryExpiredError
from app.integrations.gmail.parser import parse_message
from app.models import AccountStatus, ConnectedAccount, SyncState
from app.repositories import account_repository as accounts
from app.repositories import email_repository as emails
from app.repositories import job_repository as jobs
from app.services.google_access import AccountReauthRequired, GoogleAccess
from app.services.processing import Processor

log = get_logger("radar.sync")

INITIAL_SYNC = "gmail.initial_sync"
INITIAL_SYNC_PAGE = "gmail.initial_sync_page"
INCREMENTAL_SYNC = "gmail.sync"
PURGE_ACCOUNT = "gmail.purge_account"

EXCLUDED_LABELS = frozenset({"DRAFT", "SPAM", "TRASH"})


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class HistoryDelta:
    added: set[str] = field(default_factory=set)
    deleted: set[str] = field(default_factory=set)
    labels: dict[str, list[str]] = field(default_factory=dict)

    def absorb(self, record: dict[str, Any]) -> None:
        for item in record.get("messagesAdded") or []:
            gid = item["message"]["id"]
            self.added.add(gid)
            self.deleted.discard(gid)
        for item in record.get("messagesDeleted") or []:
            gid = item["message"]["id"]
            self.deleted.add(gid)
            self.added.discard(gid)
            self.labels.pop(gid, None)
        for key in ("labelsAdded", "labelsRemoved"):
            for item in record.get(key) or []:
                message = item["message"]
                if "labelIds" in message:  # current full label set after the change
                    self.labels[message["id"]] = list(message["labelIds"])


class SyncService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        access: GoogleAccess,
        llm: LLMGateway | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.access = access
        self.processor = Processor(session, settings, access, llm)

    def _gmail(self, account: ConnectedAccount) -> GmailClient:
        return self.access.gmail(self.session, account.id)

    async def _lock_active(self, account_id: uuid.UUID) -> ConnectedAccount | None:
        account = await accounts.lock_by_id(self.session, account_id)
        if account is None or account.status != AccountStatus.ACTIVE.value:
            return None
        return account

    # --- initial sync ---------------------------------------------------------------------

    async def start_initial_sync(self, account_id: uuid.UUID) -> None:
        account = await self._lock_active(account_id)
        if account is None:
            return
        profile = await self._gmail(account).get_profile()
        await accounts.update_account(
            self.session,
            account.id,
            sync_state=SyncState.INITIAL_SYNC.value,
            gmail_history_id=int(profile["historyId"]),
            last_sync_error=None,
        )
        await self._enqueue_page(account, page_token=None, fetched=0, run=uuid.uuid4().hex[:12])

    async def initial_sync_page(
        self, account_id: uuid.UUID, *, page_token: str | None, fetched: int, run: str
    ) -> None:
        account = await self._lock_active(account_id)
        if account is None or account.sync_state != SyncState.INITIAL_SYNC.value:
            return
        remaining = self.settings.sync_max_messages - fetched
        gmail = self._gmail(account)
        ids, next_token = await gmail.list_message_ids(
            query=f"newer_than:{self.settings.sync_window_days}d",
            page_token=page_token,
            max_results=min(self.settings.sync_page_size, remaining),
        )
        ids = ids[:remaining]
        new_ids = [
            i
            for i in ids
            if i not in await emails.existing_gmail_ids(self.session, account.id, ids)
        ]
        await self._fetch_and_store(account, gmail, new_ids)
        fetched += len(ids)

        if next_token and fetched < self.settings.sync_max_messages:
            await self._enqueue_page(account, page_token=next_token, fetched=fetched, run=run)
            return
        now = _now()
        await accounts.update_account(
            self.session,
            account.id,
            sync_state=SyncState.IDLE.value,
            initial_sync_completed_at=now,
            last_synced_at=now,
        )
        log.info("initial_sync_completed", account_id=str(account.id), messages=fetched)
        # Catch up on anything that arrived while the initial sync was running.
        await self.enqueue_incremental(account.id, account.user_id, reason=f"post-initial:{run}")

    async def _enqueue_page(
        self, account: ConnectedAccount, *, page_token: str | None, fetched: int, run: str
    ) -> None:
        await jobs.enqueue(
            self.session,
            INITIAL_SYNC_PAGE,
            {
                "account_id": str(account.id),
                "page_token": page_token,
                "fetched": fetched,
                "run": run,
            },
            user_id=account.user_id,
            idempotency_key=f"{INITIAL_SYNC_PAGE}:{account.id}:{run}:{fetched}",
        )

    # --- incremental sync -----------------------------------------------------------------

    async def incremental_sync(self, account_id: uuid.UUID) -> None:
        account = await self._lock_active(account_id)
        if account is None:
            return
        if account.sync_state in (SyncState.PENDING.value, SyncState.ERROR.value):
            await self.enqueue_initial(account, reason="incremental-before-initial")
            return
        if account.sync_state != SyncState.IDLE.value or account.gmail_history_id is None:
            return  # initial sync in progress

        gmail = self._gmail(account)
        delta = HistoryDelta()
        page_token: str | None = None
        latest = account.gmail_history_id
        try:
            while True:
                page = await gmail.list_history(
                    start_history_id=account.gmail_history_id, page_token=page_token
                )
                for record in page.get("history") or []:
                    delta.absorb(record)
                latest = max(latest, int(page.get("historyId", latest)))
                page_token = page.get("nextPageToken")
                if not page_token:
                    break
        except HistoryExpiredError:
            log.warning("history_expired_resync", account_id=str(account.id))
            await accounts.update_account(
                self.session, account.id, sync_state=SyncState.PENDING.value, gmail_history_id=None
            )
            await self.enqueue_initial(account, reason=f"resync:{account.gmail_history_id}")
            return

        await emails.delete_messages(self.session, account.id, delta.deleted)
        already = await emails.existing_gmail_ids(self.session, account.id, delta.added)
        await self._fetch_and_store(account, gmail, [i for i in delta.added if i not in already])
        relabel_only = {k: v for k, v in delta.labels.items() if k not in delta.added}
        excluded = [gid for gid, labels in relabel_only.items() if EXCLUDED_LABELS & set(labels)]
        await emails.delete_messages(self.session, account.id, excluded)
        for gid, labels in relabel_only.items():
            if gid not in excluded:
                await emails.update_labels(self.session, account.id, gid, labels)

        await accounts.update_account(
            self.session, account.id, gmail_history_id=latest, last_synced_at=_now()
        )
        log.info(
            "incremental_sync_done",
            account_id=str(account.id),
            added=len(delta.added),
            deleted=len(delta.deleted),
            relabeled=len(relabel_only),
        )

    # --- shared ---------------------------------------------------------------------------

    async def _fetch_and_store(
        self, account: ConnectedAccount, gmail: GmailClient, gmail_ids: list[str]
    ) -> None:
        async def fetch(gid: str) -> dict[str, Any] | None:
            try:
                return await gmail.get_message(gid)
            except GmailNotFoundError:
                return None  # deleted between listing and fetching

        resources = await asyncio.gather(*(fetch(gid) for gid in gmail_ids))
        for resource in resources:
            if resource is None:
                continue
            parsed = parse_message(resource)
            if EXCLUDED_LABELS & set(parsed.label_ids):
                await emails.delete_messages(self.session, account.id, [parsed.gmail_id])
                continue
            email_id = await emails.upsert_message(
                self.session, user_id=account.user_id, account_id=account.id, msg=parsed
            )
            # Classify + prioritise while the body is in memory; it is never stored.
            await self.processor.after_sync(account, email_id, parsed)

    async def enqueue_initial(self, account: ConnectedAccount, *, reason: str) -> None:
        await jobs.enqueue(
            self.session,
            INITIAL_SYNC,
            {"account_id": str(account.id)},
            user_id=account.user_id,
            idempotency_key=f"{INITIAL_SYNC}:{account.id}:{reason}",
        )

    async def enqueue_incremental(
        self, account_id: uuid.UUID, user_id: uuid.UUID, *, reason: str
    ) -> int | None:
        return await jobs.enqueue(
            self.session,
            INCREMENTAL_SYNC,
            {"account_id": str(account_id)},
            user_id=user_id,
            idempotency_key=f"{INCREMENTAL_SYNC}:{account_id}:{reason}",
        )

    async def mark_reauth_required(self, account_id: uuid.UUID) -> None:
        await accounts.update_account(
            self.session,
            account_id,
            status=AccountStatus.REAUTH_REQUIRED.value,
            last_sync_error="Google access expired or was revoked. Reconnect to resume sync.",
        )
        log.warning("account_reauth_required", account_id=str(account_id))


__all__ = [
    "INCREMENTAL_SYNC",
    "INITIAL_SYNC",
    "INITIAL_SYNC_PAGE",
    "PURGE_ACCOUNT",
    "AccountReauthRequired",
    "SyncService",
]
