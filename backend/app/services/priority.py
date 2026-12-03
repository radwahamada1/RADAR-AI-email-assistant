"""Transparent priority scoring (docs/ML_STRATEGY.md §9).

Additive points with every contribution recorded, so the UI can show *why* an email is
Critical/High/Medium/Low. No LLM involved; insights (deadlines, action required) add points when
available. Weights are deliberately simple and centralised here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

LABEL_POINTS = {
    "job_application": 18,
    "finance": 12,
    "security_account": 12,
    "travel": 10,
    "customer_support": 8,
    "reminders": 8,
    "business": 8,
    "events": 6,
    "personal": 8,
    "newsletters": -12,
    "promotions": -18,
}
LEVELS = ((70, "critical"), (45, "high"), (25, "medium"))
BASE = 25


@dataclass
class PriorityInput:
    labels: list[str]
    label_scores: dict[str, float]
    sender_address: str | None
    direct_to_user: bool
    bulk: bool
    sender_rule: str | None = None  # "important" | "muted" | None
    action_required: bool = False
    due_at: datetime | None = None
    unread: bool = True
    gmail_important: bool = False  # Gmail's own IMPORTANT label
    starred: bool = False
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class PriorityResult:
    score: int
    level: str
    reasons: list[dict[str, object]]


def level_for(score: int) -> str:
    for threshold, name in LEVELS:
        if score >= threshold:
            return name
    return "low"


def score(p: PriorityInput) -> PriorityResult:
    reasons: list[dict[str, object]] = []

    def add(points: int, factor: str) -> None:
        if points:
            reasons.append({"factor": factor, "points": points})

    if p.sender_rule == "important":
        add(30, "Sender marked important")
    elif p.sender_rule == "muted":
        add(-30, "Sender muted")
    if p.starred:
        add(20, "Starred in Gmail")
    if p.gmail_important:
        add(12, "Marked important by Gmail")
    if p.bulk:
        add(-10, "Bulk or mailing-list email")
    elif p.direct_to_user:
        add(5, "Sent directly to you")
    for label in p.labels:
        pts = round(LABEL_POINTS.get(label, 0) * min(1.0, p.label_scores.get(label, 1.0) + 0.2))
        add(pts, f"Category: {label.replace('_', ' ')}")
    if p.action_required:
        add(15, "Asks you to do something")
    if p.due_at is not None:
        hours = (p.due_at - p.now).total_seconds() / 3600
        if hours < -168:
            pass  # a deadline that passed over a week ago no longer makes the email urgent
        elif hours < 0:
            add(35, "Deadline passed")
        elif hours <= 24:
            add(25, "Due within 24 hours")
        elif hours <= 72:
            add(15, "Due within 3 days")
        elif hours <= 168:
            add(8, "Due this week")
    total = max(0, min(100, BASE + sum(int(r["points"]) for r in reasons)))  # type: ignore[call-overload]
    return PriorityResult(total, level_for(total), reasons)
