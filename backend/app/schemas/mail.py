from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class AccountOut(BaseModel):
    id: uuid.UUID
    email: str
    status: str
    sync_state: str
    initial_sync_completed_at: datetime | None
    last_synced_at: datetime | None
    last_sync_error: str | None
    email_count: int
    pending_jobs: int
    scopes: list[str]


class AccountList(BaseModel):
    accounts: list[AccountOut]


class DisconnectResult(BaseModel):
    google_revoked: bool
    data_purge: str = "scheduled"


class SyncRequested(BaseModel):
    queued: int


class AddressOut(BaseModel):
    name: str | None
    address: str


class AttachmentOut(BaseModel):
    filename: str
    mime_type: str
    size: int


class EmailSummary(BaseModel):
    id: uuid.UUID
    thread_id: uuid.UUID
    from_name: str | None
    from_address: str | None
    subject: str | None
    snippet: str | None
    internal_date: datetime
    is_unread: bool
    labels: list[str]  # Gmail system labels
    has_attachments: bool
    categories: list[str] = []  # RADAR classifier labels
    uncertain_categories: list[str] = []
    priority_level: str | None = None
    priority_score: int | None = None
    summary: str | None = None  # AI summary, when analysed
    action_required: bool = False  # asks the user to do something (rules or AI)
    urgent: bool = False  # has an open deadline within 72 hours, or is critical
    important: bool = False  # importance, independent of action_required
    insight_state: str = "none"


class EmailPage(BaseModel):
    items: list[EmailSummary]
    next_cursor: str | None


class FactOut(BaseModel):
    statement: str
    kind: str
    evidence: str


class InsightOut(BaseModel):
    summary: str
    purpose: str | None
    action_required: bool
    facts: list[FactOut]
    next_steps: list[str]
    people: list[dict[str, str | None]]
    model: str
    created_at: datetime


class TaskOut(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    status: str
    priority: str
    origin: str
    due_at: datetime | None
    due_precision: str
    due_text: str | None
    confidence: float | None
    evidence: str | None
    source_email_id: uuid.UUID | None
    source_subject: str | None = None
    created_at: datetime
    category: str = "other"
    remind_at: datetime | None = None
    user_edited: bool = False


class EmailDetailOut(EmailSummary):
    to: list[AddressOut]
    cc: list[AddressOut]
    attachments: list[AttachmentOut]
    body_text: str
    body_truncated: bool
    label_scores: dict[str, float] = {}
    priority_reasons: list[dict[str, object]] = []
    labels_corrected: bool = False
    insight: InsightOut | None = None
    tasks: list[TaskOut] = []


class ThreadOut(BaseModel):
    id: uuid.UUID
    subject: str | None
    last_message_at: datetime | None
    message_count: int
    emails: list[EmailSummary]
