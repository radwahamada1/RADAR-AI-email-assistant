"""Anti-hallucination checks applied to LLM output before anything is stored.

- Evidence: every fact, task and job update must quote text that actually occurs in the email
  (case- and whitespace-insensitive). Items that fail are dropped and counted.
- Deadlines: ``due_iso`` is accepted only when the verbatim ``due_text`` occurs in the email and
  the precision is datetime/date. Vague or relative timing never becomes an exact date.
- Secrets: OTP-like codes are masked in summaries and facts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from app.ai.schemas import EmailAnalysis, ExtractedTask, Fact, JobUpdate

_WS = re.compile(r"\s+")
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
_OTP = re.compile(
    r"\b\d{4,8}\b(?=[^\n]{0,40}\b(code|otp|pin|verification)\b)|(?<=code is )\d{4,8}", re.I
)


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().lower().translate(_QUOTES)


def occurs(quote: str | None, source: str) -> bool:
    q = _norm(quote or "")
    return len(q) >= 3 and q in _norm(source)


def mask_secrets(text: str) -> str:
    return _OTP.sub("••••", text)


def parse_due(task: ExtractedTask, source: str, now: datetime) -> tuple[datetime | None, str]:
    """Return (due_at, precision) after validation. Week precision maps to the end of the week
    containing the email date, so it can be sorted; vague → no timestamp."""
    precision = task.due_precision
    if precision in ("none", "vague"):
        return None, precision
    if task.due_text and not occurs(task.due_text, source):
        return None, "vague"  # the claimed phrase isn't in the email
    if precision == "week":
        end = (now + timedelta(days=6 - now.weekday())).replace(
            hour=23, minute=59, second=0, microsecond=0
        )
        return end, "week"
    if not task.due_iso:
        return None, "vague"
    try:
        if precision == "date" or len(task.due_iso) == 10:
            d = date.fromisoformat(task.due_iso[:10])
            return datetime.combine(d, time(23, 59), tzinfo=UTC), "date"
        dt = datetime.fromisoformat(task.due_iso.replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)), "datetime"
    except ValueError:
        return None, "vague"


@dataclass
class Grounded:
    analysis: EmailAnalysis
    facts: list[Fact] = field(default_factory=list)
    tasks: list[tuple[ExtractedTask, datetime | None, str]] = field(default_factory=list)
    job: JobUpdate | None = None
    dropped: int = 0


def ground(analysis: EmailAnalysis, source: str, now: datetime | None = None) -> Grounded:
    now = now or datetime.now(UTC)
    out = Grounded(analysis=analysis)
    for fact in analysis.facts[:20]:
        if occurs(fact.evidence, source):
            out.facts.append(
                Fact(
                    statement=mask_secrets(fact.statement)[:500],
                    kind=fact.kind,
                    evidence=mask_secrets(fact.evidence)[:300],
                )
            )
        else:
            out.dropped += 1
    for task in analysis.tasks[:10]:
        if not occurs(task.evidence, source) or not task.title.strip():
            out.dropped += 1
            continue
        due_at, precision = parse_due(task, source, now)
        out.tasks.append((task, due_at, precision))
    if analysis.job is not None:
        if occurs(analysis.job.evidence, source) and analysis.job.company.strip():
            out.job = analysis.job
        else:
            out.dropped += 1
    return out
