from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class AccountStatus(StrEnum):
    ACTIVE = "active"
    REAUTH_REQUIRED = "reauth_required"  # Google grant expired/revoked; sync paused
    DISCONNECTED = "disconnected"  # user disconnected; data purge scheduled


class SyncState(StrEnum):
    PENDING = "pending"  # connected, initial sync not started
    INITIAL_SYNC = "initial_sync"
    IDLE = "idle"  # caught up; incremental syncs run periodically
    ERROR = "error"


class ConnectedAccount(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A Gmail account connected to a RADAR user."""

    __tablename__ = "connected_accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, server_default="google")
    provider_account_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(CITEXT, nullable=False)
    granted_scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=AccountStatus.ACTIVE.value
    )
    sync_state: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=SyncState.PENDING.value
    )
    gmail_history_id: Mapped[int | None] = mapped_column(BigInteger)
    initial_sync_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("provider", "provider_account_sub"),
        CheckConstraint(
            "status IN ('active', 'reauth_required', 'disconnected')", name="status_valid"
        ),
        CheckConstraint(
            "sync_state IN ('pending', 'initial_sync', 'idle', 'error')", name="sync_state_valid"
        ),
        Index("ix_connected_accounts_user_id", "user_id"),
    )


class OAuthCredential(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Envelope-encrypted Google refresh token (see app/security/vault.py). Never plaintext."""

    __tablename__ = "oauth_credentials"

    connected_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("connected_accounts.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    refresh_token_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_version: Mapped[str] = mapped_column(String(32), nullable=False)


class OAuthState(UUIDPrimaryKeyMixin, Base):
    """Single-use OAuth ``state`` with its encrypted PKCE verifier (10-minute lifetime)."""

    __tablename__ = "oauth_states"

    state_hash: Mapped[bytes] = mapped_column(LargeBinary(32), nullable=False, unique=True)
    code_verifier_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_version: Mapped[str] = mapped_column(String(32), nullable=False)
    redirect_uri: Mapped[str] = mapped_column(Text, nullable=False)
    scope_profile: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_oauth_states_expires_at", "expires_at"),)
