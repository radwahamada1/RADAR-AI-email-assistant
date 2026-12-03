from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssistantMessageIn(_Strict):
    conversation_id: uuid.UUID | None = None
    text: str = Field(min_length=1, max_length=4000)
    timezone: str = Field(default="UTC", max_length=64, pattern=r"^[A-Za-z0-9_+\-/]+$")


class ProposalOut(BaseModel):
    id: uuid.UUID
    action_type: Literal["create_draft", "create_calendar_event", "trash_emails", "archive_emails"]
    summary: str
    consequences: list[str]
    warnings: list[str]
    preview: dict[str, Any]
    args_hash: str
    status: str
    expires_at: datetime
    result: dict[str, Any] | None = None
    error: str | None = None


class MessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    email_ids: list[uuid.UUID] = []
    proposals: list[ProposalOut] = []


class AssistantReply(BaseModel):
    conversation_id: uuid.UUID
    message: MessageOut


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str | None
    updated_at: datetime


class ConversationList(BaseModel):
    items: list[ConversationOut]


class ConversationDetail(BaseModel):
    id: uuid.UUID
    title: str | None
    messages: list[MessageOut]


class ProposalList(BaseModel):
    items: list[ProposalOut]


class ApproveIn(_Strict):
    args_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
