from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.mail import EmailSummary, TaskOut


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LabelCorrection(_Strict):
    labels: list[str] = Field(max_length=11)


class AnalyzeQueued(BaseModel):
    queued: bool
    reason: str | None = None


TaskCategory = Literal[
    "registration",
    "application",
    "assignment",
    "payment",
    "document",
    "event",
    "meeting",
    "follow_up",
    "action",
    "other",
]


class TaskCreate(_Strict):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    due_at: datetime | None = None
    priority: Literal["critical", "high", "medium", "low"] = "medium"
    category: TaskCategory = "other"
    remind_at: datetime | None = None


class TaskUpdate(_Strict):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    status: Literal["suggested", "confirmed", "done", "dismissed"] | None = None
    due_at: datetime | None = None
    due_precision: Literal["datetime", "date", "week", "vague", "none"] | None = None
    priority: Literal["critical", "high", "medium", "low"] | None = None
    category: TaskCategory | None = None
    remind_at: datetime | None = None


class TaskList(BaseModel):
    items: list[TaskOut]


class JobEventOut(BaseModel):
    stage: str
    occurred_at: datetime
    note: str | None
    source_email_id: uuid.UUID | None


class JobOut(BaseModel):
    id: uuid.UUID
    company: str
    position: str | None
    status: str
    applied_on: date | None
    next_interview_at: datetime | None
    next_action: str | None
    follow_up_on: date | None
    last_activity_at: datetime | None
    events: list[JobEventOut] = []


class JobList(BaseModel):
    items: list[JobOut]


class JobUpdateIn(_Strict):
    status: (
        Literal["applied", "assessment", "interviewing", "offer", "rejected", "withdrawn"] | None
    ) = None
    next_action: str | None = Field(default=None, max_length=300)
    follow_up_on: date | None = None


class CalendarEntryOut(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    location: str | None
    kind: str
    starts_at: datetime
    ends_at: datetime | None
    all_day: bool
    status: str
    origin: str
    confidence: float | None
    evidence: str | None
    source_email_id: uuid.UUID | None
    source_subject: str | None = None
    google_event_id: str | None = None
    user_edited: bool = False


class DashboardOut(BaseModel):
    needs_attention: list[EmailSummary] = []
    upcoming_events: list[CalendarEntryOut] = []
    unread_notifications: int = 0
    important: list[EmailSummary]
    overdue: list[TaskOut]
    due_today: list[TaskOut]
    due_soon: list[TaskOut]
    suggested_tasks: int
    open_tasks: int
    active_applications: int
    upcoming_interviews: list[JobOut]
    pending_approvals: int
    unread_count: int
    ai_enabled: bool


CleanupCategory = Literal["promotions", "social", "updates", "forums"]


class PreferencesOut(BaseModel):
    ai_enabled: bool
    notifications_enabled: bool
    reply_tone: str
    theme: str = "system"
    assistant_detail: str = "concise"
    auto_extract_tasks: bool = True
    auto_extract_events: bool = True
    auto_confirm_confidence: float = 0.85
    important_min_priority: str = "high"
    low_priority_suggestions: bool = True
    notify_important_email: bool = True
    notify_new_tasks: bool = True
    notify_new_events: bool = True
    notify_suggestions: bool = True
    desktop_notifications: bool = True
    calendar_default_view: str = "month"
    calendar_auto_add: bool = True
    cleanup_enabled: bool = False
    cleanup_categories: list[str] = ["promotions", "social", "updates"]
    cleanup_older_than_days: int = 30
    cleanup_interval_days: int = 7
    cleanup_last_run_at: datetime | None = None


class PreferencesIn(_Strict):
    ai_enabled: bool | None = None
    notifications_enabled: bool | None = None
    reply_tone: Literal["professional", "friendly", "concise"] | None = None
    theme: Literal["system", "light", "dark"] | None = None
    assistant_detail: Literal["concise", "detailed"] | None = None
    auto_extract_tasks: bool | None = None
    auto_extract_events: bool | None = None
    auto_confirm_confidence: float | None = Field(default=None, ge=0.5, le=1.0)
    important_min_priority: Literal["critical", "high", "medium"] | None = None
    low_priority_suggestions: bool | None = None
    notify_important_email: bool | None = None
    notify_new_tasks: bool | None = None
    notify_new_events: bool | None = None
    notify_suggestions: bool | None = None
    desktop_notifications: bool | None = None
    calendar_default_view: Literal["month", "week"] | None = None
    calendar_auto_add: bool | None = None
    cleanup_enabled: bool | None = None
    cleanup_categories: list[CleanupCategory] | None = Field(
        default=None, min_length=1, max_length=4
    )
    cleanup_older_than_days: int | None = Field(default=None, ge=7, le=3650)
    cleanup_interval_days: Literal[1, 7, 14, 30] | None = None


class SenderRuleIn(_Strict):
    pattern: str = Field(
        min_length=3, max_length=320, pattern=r"^([^@\s]+@[^@\s]+\.[^@\s]+|@[^@\s]+\.[^@\s]+)$"
    )
    effect: Literal["important", "muted"]


class SenderRuleOut(BaseModel):
    id: uuid.UUID
    pattern: str
    effect: str


class Capabilities(BaseModel):
    google: bool
    ai: bool
    ai_model: str | None
    can_create_drafts: bool
    can_create_events: bool
    can_manage_inbox: bool = False  # gmail.modify granted: bulk actions, cleanup
