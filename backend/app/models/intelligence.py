"""Models for classification feedback, preferences, AI insights, tasks, job applications,
the assistant (conversations, action proposals) and notifications."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


def _user_fk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )


class ClassificationFeedback(UUIDPrimaryKeyMixin, Base):
    """A user's label correction. Used for evaluation; training use requires explicit opt-in."""

    __tablename__ = "classification_feedback"

    user_id: Mapped[uuid.UUID] = _user_fk()
    email_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("emails.id", ondelete="CASCADE"), nullable=False
    )
    previous_labels: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    corrected_labels: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("ix_classification_feedback_user_id", "user_id"),)


class SenderRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """User-defined sender importance: 'important' boosts priority, 'muted' lowers it."""

    __tablename__ = "sender_rules"

    user_id: Mapped[uuid.UUID] = _user_fk()
    pattern: Mapped[str] = mapped_column(CITEXT, nullable=False)  # address or @domain
    effect: Mapped[str] = mapped_column(String(16), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "pattern"),
        CheckConstraint("effect IN ('important', 'muted')", name="effect_valid"),
    )


class UserPreferences(TimestampMixin, Base):
    __tablename__ = "user_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    ai_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    reply_tone: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="professional"
    )
    # --- appearance & assistant ---
    theme: Mapped[str] = mapped_column(String(8), nullable=False, server_default="system")
    assistant_detail: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="concise"
    )
    # --- automation ---
    auto_extract_tasks: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    auto_extract_events: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    # Extracted items at/above this confidence with an exact date are confirmed automatically.
    auto_confirm_confidence: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0.85"
    )
    # Minimum priority level that counts as "important" (notifications, triage).
    important_min_priority: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="high"
    )
    low_priority_suggestions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    # --- notifications ---
    notify_important_email: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    notify_new_tasks: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    notify_new_events: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    notify_suggestions: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    desktop_notifications: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    # --- calendar ---
    calendar_default_view: Mapped[str] = mapped_column(
        String(8), nullable=False, server_default="month"
    )
    calendar_auto_add: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # --- cleanup (opt-in) ---
    cleanup_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    cleanup_categories: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{promotions,social,updates}'::text[]")
    )
    cleanup_older_than_days: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="30"
    )
    cleanup_interval_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="7")
    cleanup_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("theme IN ('system', 'light', 'dark')", name="theme_valid"),
        CheckConstraint("assistant_detail IN ('concise', 'detailed')", name="detail_valid"),
        CheckConstraint(
            "important_min_priority IN ('critical', 'high', 'medium')", name="min_priority_valid"
        ),
        CheckConstraint("calendar_default_view IN ('month', 'week')", name="calendar_view_valid"),
        CheckConstraint(
            "auto_confirm_confidence >= 0 AND auto_confirm_confidence <= 1",
            name="confidence_range",
        ),
        CheckConstraint("cleanup_older_than_days BETWEEN 1 AND 3650", name="cleanup_age_range"),
        CheckConstraint("cleanup_interval_days BETWEEN 1 AND 90", name="cleanup_interval_range"),
    )


class EmailInsight(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """LLM understanding of one email. Every fact passed a grounding check (evidence quoted from
    the email) before being stored; dropped facts are counted, never stored."""

    __tablename__ = "email_insights"

    user_id: Mapped[uuid.UUID] = _user_fk()
    email_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("emails.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    purpose: Mapped[str | None] = mapped_column(Text)
    action_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    facts: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    people: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    next_steps: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    llm_model: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    dropped_items: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    __table_args__ = (Index("ix_email_insights_user_id", "user_id"),)


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tasks"

    user_id: Mapped[uuid.UUID] = _user_fk()
    source_email_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("emails.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(16), nullable=False, server_default="extracted")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="suggested")
    priority: Mapped[str] = mapped_column(String(16), nullable=False, server_default="medium")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_precision: Mapped[str] = mapped_column(String(16), nullable=False, server_default="none")
    due_text: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    evidence: Mapped[str | None] = mapped_column(Text)
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    category: Mapped[str] = mapped_column(String(32), nullable=False, server_default="other")
    remind_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # True once the user changed the task: automated re-extraction never overwrites it.
    user_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    __table_args__ = (
        UniqueConstraint("user_id", "dedup_key"),
        CheckConstraint(
            "status IN ('suggested', 'confirmed', 'done', 'dismissed')", name="status_valid"
        ),
        CheckConstraint(
            "due_precision IN ('datetime', 'date', 'week', 'vague', 'none')", name="precision_valid"
        ),
        CheckConstraint("origin IN ('extracted', 'rules', 'manual', 'agent')", name="origin_valid"),
        CheckConstraint(
            "category IN ('registration', 'application', 'assignment', 'payment', 'document', "
            "'event', 'meeting', 'follow_up', 'action', 'other')",
            name="category_valid",
        ),
        Index("ix_tasks_user_status_due", "user_id", "status", "due_at"),
    )


class JobApplication(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "job_applications"

    user_id: Mapped[uuid.UUID] = _user_fk()
    company: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="applied")
    applied_on: Mapped[date | None] = mapped_column(Date)
    next_interview_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_action: Mapped[str | None] = mapped_column(Text)
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    match_key: Mapped[str] = mapped_column(String(300), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "match_key"),
        CheckConstraint(
            "status IN ('applied', 'assessment', 'interviewing', 'offer', 'rejected', 'withdrawn')",
            name="status_valid",
        ),
    )


class JobApplicationEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "job_application_events"

    user_id: Mapped[uuid.UUID] = _user_fk()
    job_application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False
    )
    source_email_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("emails.id", ondelete="SET NULL")
    )
    stage: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("job_application_id", "source_email_id", "stage"),
        Index("ix_job_application_events_app", "job_application_id"),
    )


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "conversations"

    user_id: Mapped[uuid.UUID] = _user_fk()
    title: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_conversations_user_id", "user_id"),)


class Message(UUIDPrimaryKeyMixin, Base):
    """One chat turn. ``meta`` holds email references, proposal ids, tool-step summaries
    (arguments redacted) and token usage."""

    __tablename__ = "messages"

    user_id: Mapped[uuid.UUID] = _user_fk()
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role_valid"),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )


class ActionProposal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An action the agent proposed. Executed only after the user approves these exact frozen
    arguments (approval must present ``args_hash``)."""

    __tablename__ = "action_proposals"

    user_id: Mapped[uuid.UUID] = _user_fk()
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL")
    )
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    frozen_args: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    args_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    consequences: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    warnings: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'rejected', 'expired', 'executed', 'failed')",
            name="status_valid",
        ),
        CheckConstraint(
            "action_type IN ('create_draft', 'create_calendar_event', 'trash_emails', "
            "'archive_emails')",
            name="type_valid",
        ),
        Index("ix_action_proposals_user_status", "user_id", "status"),
    )


class Notification(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "notifications"

    user_id: Mapped[uuid.UUID] = _user_fk()
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    ref_type: Mapped[str | None] = mapped_column(String(32))
    ref_id: Mapped[str | None] = mapped_column(String(64))
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Notification Center: category groups kinds; read/dismissed drive the toolbar badge.
    category: Mapped[str] = mapped_column(String(16), nullable=False, server_default="reminder")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("user_id", "dedup_key"),
        Index("ix_notifications_user_undelivered", "user_id", "delivered_at"),
        Index("ix_notifications_user_open", "user_id", "dismissed_at", "read_at"),
        CheckConstraint(
            "category IN ('reminder', 'email', 'task', 'event', 'suggestion', 'cleanup', 'system')",
            name="category_valid",
        ),
    )


class CalendarEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An event, meeting or appointment detected in an email (or added by the user). Deadlines
    stay tasks; the calendar view shows both, but they are different records."""

    __tablename__ = "calendar_entries"

    user_id: Mapped[uuid.UUID] = _user_fk()
    source_email_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("emails.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="event")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    all_day: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="suggested")
    origin: Mapped[str] = mapped_column(String(16), nullable=False, server_default="rules")
    confidence: Mapped[float | None] = mapped_column(Float)
    evidence: Mapped[str | None] = mapped_column(Text)
    user_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    google_event_id: Mapped[str | None] = mapped_column(String(200))
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "dedup_key"),
        Index("ix_calendar_entries_user_starts", "user_id", "starts_at"),
        CheckConstraint("status IN ('suggested', 'confirmed', 'dismissed')", name="status_valid"),
        CheckConstraint("origin IN ('extracted', 'rules', 'manual', 'agent')", name="origin_valid"),
        CheckConstraint(
            "kind IN ('event', 'meeting', 'appointment', 'interview')", name="kind_valid"
        ),
        CheckConstraint("ends_at IS NULL OR ends_at >= starts_at", name="ends_after_start"),
    )


class CleanupRun(UUIDPrimaryKeyMixin, Base):
    """One automatic or manual cleanup pass. ``message_ids`` lists exactly what was moved to
    Gmail's Trash, so the run can be reviewed and undone (untrash) while Gmail keeps it."""

    __tablename__ = "cleanup_runs"

    user_id: Mapped[uuid.UUID] = _user_fk()
    connected_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False
    )
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="running")
    categories: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    older_than_days: Mapped[int] = mapped_column(Integer, nullable=False)
    candidates: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    trashed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    protected: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    message_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_cleanup_runs_user_started", "user_id", "started_at"),
        CheckConstraint("trigger IN ('scheduled', 'manual')", name="trigger_valid"),
        CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'undone')", name="status_valid"
        ),
    )
