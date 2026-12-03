"""Connected-account operations for the signed-in user: list, sync status, sync now, disconnect."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.models import AccountStatus, ConnectedAccount, Job, SyncState
from app.repositories import account_repository as accounts
from app.repositories import audit_repository as audit
from app.repositories import email_repository as emails
from app.repositories import job_repository as jobs
from app.services.google_access import GoogleAccess
from app.services.sync_service import PURGE_ACCOUNT, SyncService

log = get_logger("radar.accounts")


@dataclass(frozen=True, slots=True)
class AccountView:
    account: ConnectedAccount
    email_count: int
    pending_jobs: int


class AccountService:
    def __init__(self, session: AsyncSession, access: GoogleAccess | None) -> None:
        self.session = session
        self.access = access

    async def _pending_jobs(self, account_id: uuid.UUID) -> int:
        return int(
            (
                await self.session.execute(
                    select(func.count()).where(
                        Job.status.in_(["queued", "running"]),
                        Job.payload["account_id"].astext == str(account_id),
                    )
                )
            ).scalar_one()
        )

    async def list_accounts(self, user_id: uuid.UUID) -> list[AccountView]:
        views = []
        for account in await accounts.list_for_user(self.session, user_id):
            pending = await self._pending_jobs(account.id)
            views.append(
                AccountView(
                    account, await emails.count_for_account(self.session, account.id), pending
                )
            )
        return views

    async def request_sync(self, user_id: uuid.UUID) -> int:
        """Queue an immediate sync for each of the user's active accounts (coalesced per minute)."""
        assert self.access is not None
        service = SyncService(self.session, self.access.settings, self.access)
        bucket = int(time.time() // 60)
        queued = 0
        for account in await accounts.list_for_user(self.session, user_id):
            if account.status != AccountStatus.ACTIVE.value:
                continue
            stalled = (
                account.sync_state == SyncState.INITIAL_SYNC.value
                and await self._pending_jobs(account.id) == 0
            )
            if account.sync_state in (SyncState.PENDING.value, SyncState.ERROR.value) or stalled:
                # (Re)start the initial sync; a stalled one (its job died) restarts safely
                # because upserts are idempotent.
                await service.enqueue_initial(account, reason=f"manual:{bucket}")
                queued += 1
            elif await service.enqueue_incremental(account.id, user_id, reason=f"manual:{bucket}"):
                queued += 1
        return queued

    async def disconnect(self, user_id: uuid.UUID, account_id: uuid.UUID) -> bool:
        """Revoke Google access, delete the credential, schedule purge of synced data.

        Returns whether Google confirmed the revocation (local deletion happens regardless).
        """
        account = await accounts.get_for_user(self.session, user_id, account_id)
        if account is None or account.status == AccountStatus.DISCONNECTED.value:
            raise NotFoundError("Account not found")
        revoked = False
        if self.access is not None:
            try:
                refresh = await self.access.refresh_token(self.session, account.id)
                revoked = await self.access.oauth().revoke(refresh)
            except Exception as exc:
                log.warning("google_revoke_failed", error_type=type(exc).__name__)
            self.access.cache.drop(account.id)
        await accounts.delete_credential(self.session, account.id)
        await accounts.update_account(
            self.session,
            account.id,
            status=AccountStatus.DISCONNECTED.value,
            sync_state=SyncState.PENDING.value,
            gmail_history_id=None,
            initial_sync_completed_at=None,
        )
        await jobs.enqueue(
            self.session,
            PURGE_ACCOUNT,
            {"account_id": str(account.id)},
            user_id=user_id,
            idempotency_key=f"{PURGE_ACCOUNT}:{account.id}:{datetime.now().timestamp():.0f}",
        )
        await audit.record(
            self.session,
            user_id=user_id,
            actor="user",
            event_type="account.disconnected",
            target_type="connected_account",
            target_id=str(account.id),
            details={"google_revoked": revoked},
        )
        return revoked
