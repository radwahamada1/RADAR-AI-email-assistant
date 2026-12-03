from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class EmailThread(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "email_threads"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connected_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False
    )
    gmail_thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str | None] = mapped_column(Text)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    __table_args__ = (
        UniqueConstraint("connected_account_id", "gmail_thread_id"),
        Index("ix_email_threads_user_id_last_message_at", "user_id", "last_message_at"),
    )


class Email(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Email metadata. The body is NOT stored (docs/SECURITY.md §Data minimization); only a hash
    of the extracted text is kept, to detect changes."""

    __tablename__ = "emails"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connected_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False
    )
    thread_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("email_threads.id", ondelete="CASCADE"), nullable=False
    )
    gmail_message_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rfc822_message_id: Mapped[str | None] = mapped_column(Text)
    from_address: Mapped[str | None] = mapped_column(Text)
    from_name: Mapped[str | None] = mapped_column(Text)
    to_addresses: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    cc_addresses: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    subject: Mapped[str | None] = mapped_column(Text)
    snippet: Mapped[str | None] = mapped_column(Text)
    internal_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    gmail_label_ids: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    is_unread: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    attachments: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    list_headers: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    size_estimate: Mapped[int | None] = mapped_column(Integer)
    body_sha256: Mapped[bytes | None] = mapped_column(LargeBinary(32))
    processing_state: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="pending"
    )
    # Classification (Phase 3) — current result only; feedback keeps corrections.
    labels: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    label_scores: Mapped[dict[str, float]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    uncertain_labels: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    classifier_version: Mapped[str | None] = mapped_column(String(64))
    labels_corrected: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # Priority (transparent additive score with per-factor contributions)
    priority_score: Mapped[int | None] = mapped_column(Integer)
    priority_level: Mapped[str | None] = mapped_column(String(16))
    priority_reasons: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    # AI analysis lifecycle: none | queued | done | skipped | failed
    insight_state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="none")
    # Triage (importance vs. action are separate signals): set by rule extraction or the LLM.
    action_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # Version of the rule extractor that processed this email (None = not yet).
    rules_version: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (
        UniqueConstraint("connected_account_id", "gmail_message_id"),
        Index("ix_emails_user_id_internal_date", "user_id", "internal_date"),
        Index("ix_emails_thread_id", "thread_id"),
        Index("ix_emails_user_priority", "user_id", "priority_score"),
        Index(
            "ix_emails_unprocessed",
            "connected_account_id",
            postgresql_where=text("processing_state = 'pending'"),
        ),
    )
