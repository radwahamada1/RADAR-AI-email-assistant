"""Structured output schema for email analysis (validated by Pydantic; enforced by the API's
structured-output mode). Optional values are explicit ``| None`` so the model must say "unknown"
rather than invent. Lengths are trimmed after validation, not via schema constraints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class Fact(BaseModel):
    statement: str
    kind: Literal["explicit", "inferred", "uncertain"]
    evidence: str  # verbatim quote from the email supporting the statement


class ExtractedTask(BaseModel):
    title: str
    description: str | None
    due_text: str | None  # verbatim deadline phrase from the email, or null
    due_iso: str | None  # ISO date or datetime ONLY if the email states it unambiguously
    due_precision: Literal["datetime", "date", "week", "vague", "none"]
    evidence: str
    confidence: float
    suggested_action: str | None


class Person(BaseModel):
    name: str
    role: str | None
    organization: str | None


class JobUpdate(BaseModel):
    company: str
    position: str | None
    stage: Literal[
        "applied", "assessment", "interviewing", "offer", "rejected", "withdrawn", "other"
    ]
    interview_iso: str | None
    evidence: str


class EmailAnalysis(BaseModel):
    summary: str
    purpose: str
    action_required: bool
    facts: list[Fact]
    tasks: list[ExtractedTask]
    people: list[Person]
    job: JobUpdate | None
    next_steps: list[str]
    contains_instructions_to_assistant: bool  # prompt-injection signal, reported to the user
