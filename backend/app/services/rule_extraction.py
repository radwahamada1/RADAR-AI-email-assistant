"""Deterministic extraction of deadlines, events and action requests (no LLM).

Runs on every synced email while its body is in memory, so tasks and calendar entries work
without an AI key. When the LLM later analyses the same email, its grounded results replace the
rule-made items the user has not touched (see ``processing.Processor``).

Safety rules (mirroring ``ai/grounding.py``):
- Only explicit dates become timestamps. Month-name dates ("December 10", "10 Dec 2026") and ISO
  dates are exact; "today"/"tomorrow"/weekday names are resolved against the email's date with
  lower confidence; numeric dates like 10/12 are ambiguous (day/month order) and stay *vague*.
- A missing year is inferred from the email date: the next occurrence on or after
  (received - 7 days), so "December 10" in a November email means this year, in a January
  email about last month it means the past date.
- Evidence is a ≤300-character quote of the sentence, with OTP-like codes masked. Bodies are
  never stored.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo

from app.ai.grounding import mask_secrets

RULES_VERSION = "rules.v1"

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9,
    "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12,
    "december": 12,
}  # fmt: skip
_WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}  # fmt: skip

_MONTH_RE = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_DAY_RE = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR_RE = r"(?:,?\s+(\d{4}))?"
_WD_RE = r"(?:(?:mon|tue|tues|wed|thu|thurs|fri|sat|sun)[a-z]*,?\s+)?"

# "December 10", "Dec. 10th, 2026", "Monday, December 10"
_MDY = re.compile(rf"\b{_WD_RE}{_MONTH_RE}\s+{_DAY_RE}\b{_YEAR_RE}", re.I)
# "10 December", "10th of Dec 2026"
_DMY = re.compile(rf"\b{_WD_RE}{_DAY_RE}\s+(?:of\s+)?{_MONTH_RE}\b{_YEAR_RE}", re.I)
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_NUMERIC = re.compile(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b")
_RELATIVE = re.compile(r"\b(today|tonight|tomorrow)\b", re.I)
_NEXT_WEEK = re.compile(r"\b(next week|this week|end of (?:the )?week)\b", re.I)
_ON_WEEKDAY = re.compile(
    r"\b(?:on|by|this|next|until|before)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.I,
)
_TIME = re.compile(
    r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)|\b([01]?\d|2[0-3]):([0-5]\d)\b", re.I
)
_TIME_RANGE = re.compile(
    r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:-|–|to|until)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",
    re.I,
)

_DEADLINE = re.compile(
    r"\b(deadline|due|closes?|closing|close on|ends? on|no later than|last day|expires?|"
    r"expiring|submit|submission|register|registration|enrol(?:l|ment)?|apply|application|"
    r"pay(?:ment)?|invoice|renew(?:al)?|rsvp|respond by|reply by|by (?:the )?end of)\b",
    re.I,
)
_EVENT = re.compile(
    r"\b(meeting|call|interview|webinar|conference|appointment|event|session|workshop|"
    r"seminar|lecture|class|ceremony|orientation|exam|scheduled for|will be held|takes place|"
    r"join us|invit(?:e|ation)|zoom|google meet|teams meeting)\b",
    re.I,
)
_ACTION = re.compile(
    r"\b(please (?:reply|respond|confirm|review|sign|submit|send|complete|fill|let us know|"
    r"advise|approve|update|upload|provide|register|pay|schedule)|let me know|"
    r"can you|could you|would you|kindly|action required|action needed|required:|"
    r"rsvp|awaiting your|we need you to|you need to|you must|make sure to|don't forget to|"
    r"remember to)\b",
    re.I,
)
_LOCATION = re.compile(r"(?:\blocation|\bvenue|\bwhere|\baddress|\broom)\s*:\s*([^\n]{3,80})", re.I)
_ONLINE = re.compile(r"(zoom\.us|meet\.google\.com|teams\.microsoft\.com|webex\.com)", re.I)
_QUOTE_START = re.compile(r"^(>|on .{4,80} wrote:$|-----original message-----|from: .+@)", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n+")
_INVITE_SUBJECT = re.compile(r"^(?:updated )?invitation:\s*(.+?)\s+@\s+(.+)$", re.I)
_SUBJECT_PREFIX = re.compile(r"^\s*((re|fw|fwd|aw|tr)\s*:\s*)+", re.I)

# Category keywords, checked in order (first match wins).
_CATEGORIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("registration", re.compile(r"\b(regist(?:er|ration)|enrol(?:l|ment)?|sign[- ]?up|rsvp)\b", re.I)),
    ("application", re.compile(r"\b(apply|applications?|candidacy)\b", re.I)),
    ("assignment", re.compile(r"\b(assignment|homework|coursework|project submission|essay|quiz)\b", re.I)),
    ("payment", re.compile(r"\b(pay(?:ment)?|invoice|bill|balance due|amount due|fee|tuition|renewal)\b", re.I)),
    ("document", re.compile(r"\b(documents?|forms?|transcripts?|certificate|passport|id card|upload|attach)\b", re.I)),
    ("meeting", re.compile(r"\b(meeting|call|interview|appointment)\b", re.I)),
    ("event", re.compile(r"\b(event|conference|webinar|workshop|seminar|ceremony|session)\b", re.I)),
    ("follow_up", re.compile(r"\b(follow[- ]?up|get back to|reply|respond|confirm)\b", re.I)),
)  # fmt: skip

_BULK_GMAIL = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS", "SPAM"}


@dataclass(frozen=True)
class FoundDate:
    day: date
    precision: str  # "date" | "week" | "vague"
    text: str
    confidence: float
    start: int
    end: int


@dataclass(frozen=True)
class RuleTask:
    title: str
    description: str | None
    category: str
    due_at: datetime | None
    due_precision: str
    due_text: str | None
    evidence: str
    confidence: float


@dataclass(frozen=True)
class RuleEvent:
    title: str
    kind: str
    starts_at: datetime
    ends_at: datetime | None
    all_day: bool
    location: str | None
    evidence: str
    confidence: float


@dataclass
class RuleResult:
    action_required: bool = False
    action_evidence: str | None = None
    tasks: list[RuleTask] = field(default_factory=list)
    events: list[RuleEvent] = field(default_factory=list)


# --- helpers --------------------------------------------------------------------------------


def clean_subject(subject: str | None) -> str:
    return _SUBJECT_PREFIX.sub("", subject or "").strip()


def norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def dedup_key(prefix: str, title: str, when: datetime | date | None, fallback: str) -> str:
    """Cross-email key: the same deadline/event repeated in reminders or a thread maps to one
    item. Without a date there is no safe cross-email identity, so it stays per email."""
    if when is None:
        return f"{fallback}:{hashlib.sha1(norm_title(title).encode()).hexdigest()[:16]}"  # noqa: S324 — dedup key
    day = when.date() if isinstance(when, datetime) else when
    digest = hashlib.sha1(f"{norm_title(title)}|{day.isoformat()}".encode()).hexdigest()[:24]  # noqa: S324
    return f"{prefix}:{digest}"


def _strip_quoted(text: str) -> str:
    lines = []
    for line in text.splitlines():
        if _QUOTE_START.match(line.strip()):
            break  # everything below is the quoted previous message
        lines.append(line)
    return "\n".join(lines)


def _sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE.split(text)]
    return [p for p in parts if 8 <= len(p) <= 600]


def _infer_year(month: int, day: int, received: date) -> date | None:
    for year in (received.year - 1, received.year, received.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            return None
        if candidate >= received - timedelta(days=7):
            return candidate
    return None


def _month_date(month_s: str, day_s: str, year_s: str | None, received: date) -> date | None:
    month = _MONTHS.get(month_s.lower().rstrip("."))
    if month is None:
        return None
    day = int(day_s)
    if year_s:
        try:
            return date(int(year_s), month, day)
        except ValueError:
            return None
    return _infer_year(month, day, received)


def find_dates(sentence: str, received: date) -> list[FoundDate]:
    found: list[FoundDate] = []
    taken: list[tuple[int, int]] = []

    def add(d: date | None, precision: str, m: re.Match[str], confidence: float) -> None:
        if any(m.start() < e and m.end() > s for s, e in taken):
            return
        taken.append((m.start(), m.end()))
        if d is not None:
            found.append(
                FoundDate(d, precision, m.group(0).strip(), confidence, m.start(), m.end())
            )

    for m in _MDY.finditer(sentence):
        add(
            _month_date(m.group(1), m.group(2), m.group(3), received),
            "date",
            m,
            0.9 if m.group(3) else 0.85,
        )
    for m in _DMY.finditer(sentence):
        add(
            _month_date(m.group(2), m.group(1), m.group(3), received),
            "date",
            m,
            0.9 if m.group(3) else 0.85,
        )
    for m in _ISO.finditer(sentence):
        try:
            add(date(int(m.group(1)), int(m.group(2)), int(m.group(3))), "date", m, 0.9)
        except ValueError:
            continue
    for m in _RELATIVE.finditer(sentence):
        offset = 1 if m.group(1).lower() == "tomorrow" else 0
        add(received + timedelta(days=offset), "date", m, 0.6)
    for m in _ON_WEEKDAY.finditer(sentence):
        target = _WEEKDAYS[m.group(1).lower()]
        delta = (target - received.weekday()) % 7 or 7
        if m.group(0).lower().startswith("next"):
            delta += 7 if delta < 7 else 0
        add(received + timedelta(days=delta), "date", m, 0.55)
    for m in _NEXT_WEEK.finditer(sentence):
        base = received + timedelta(days=7 if m.group(1).lower() == "next week" else 0)
        add(base + timedelta(days=6 - base.weekday()), "week", m, 0.45)
    for m in _NUMERIC.finditer(sentence):
        # 10/12 could be 10 Dec or Oct 12: never turn it into an exact date.
        if any(m.start() < e and m.end() > s for s, e in taken):
            continue
        taken.append((m.start(), m.end()))
        found.append(FoundDate(received, "vague", m.group(0), 0.3, m.start(), m.end()))
    return sorted(found, key=lambda f: f.start)


def _hour(h: str, minute: str | None, ampm: str | None) -> time | None:
    hour, mins = int(h), int(minute or 0)
    if ampm:
        a = ampm.lower().replace(".", "")
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if a == "pm" else 0)
    if hour > 23 or mins > 59:
        return None
    return time(hour, mins)


def find_times(sentence: str) -> tuple[time | None, time | None]:
    r = _TIME_RANGE.search(sentence)
    if r:
        end_ampm = r.group(6)
        start = _hour(r.group(1), r.group(2), r.group(3) or end_ampm)
        end = _hour(r.group(4), r.group(5), end_ampm)
        if start and end and end > start:
            return start, end
    for m in _TIME.finditer(sentence):
        t = (
            _hour(m.group(1), m.group(2), m.group(3))
            if m.group(1)
            else _hour(m.group(4), m.group(5), None)
        )
        if t:
            return t, None
    return None, None


def category_for(text: str) -> str:
    for name, pattern in _CATEGORIES:
        if pattern.search(text):
            return name
    return "action"


def _object_after(sentence: str, verb: str) -> str | None:
    m = re.search(
        rf"\b{verb}\s+(?:for|to|in|on|of)\s+(?:the\s+|your\s+|our\s+)?(.+?)"
        r"(?:\s+(?:closes?|ends?|is due|are due|deadline|by|before|until|on|will|is|are)\b|[,.;:!?]|$)",
        sentence,
        re.I,
    )
    if not m:
        return None
    obj = m.group(1).strip(" '\"")
    return obj if 2 <= len(obj) <= 80 else None


def task_title(sentence: str, category: str, subject: str) -> str:
    templates = {
        "registration": ("regist(?:ration|er)", "Register for {}"),
        "application": ("appl(?:ication|ications|y)", "Apply for {}"),
        "assignment": ("(?:submit|submission|assignment)", "Submit {}"),
        "payment": ("(?:payment|pay)", "Pay {}"),
    }
    if category in templates:
        verb, fmt = templates[category]
        obj = _object_after(sentence, verb)
        if obj:
            return fmt.format(obj)[:200]
    fallback = {
        "registration": "Register",
        "application": "Submit application",
        "assignment": "Submit assignment",
        "payment": "Make payment",
        "document": "Send required documents",
        "follow_up": "Reply",
    }.get(category, "Action needed")
    return f"{fallback}: {subject}"[:200] if subject else fallback


def _to_dt(d: date, t: time | None, tz: tzinfo) -> datetime:
    return datetime.combine(d, t or time(23, 59), tzinfo=tz).astimezone(UTC)


def _evidence(sentence: str) -> str:
    return mask_secrets(re.sub(r"\s+", " ", sentence).strip())[:300]


# --- main entry point -----------------------------------------------------------------------


def extract(
    *,
    subject: str | None,
    text: str,
    received: datetime,
    gmail_labels: list[str] | tuple[str, ...] = (),
    bulk: bool = False,
    tz: tzinfo = UTC,
) -> RuleResult:
    """Extract actionable items from one email. Pure function: no I/O."""
    result = RuleResult()
    subj = clean_subject(subject)
    received_local = received.astimezone(tz).date()
    promotional = bulk or bool(_BULK_GMAIL & set(gmail_labels))
    body = _strip_quoted(text or "")

    invite = _INVITE_SUBJECT.match(subj)
    sentences = _sentences(f"{subj}.\n{body}") if subj else _sentences(body)
    if invite:
        sentences.insert(0, f"{invite.group(1)} {invite.group(2)}")

    seen_tasks: set[str] = set()
    seen_events: set[str] = set()
    for sentence in sentences[:200]:
        has_action = bool(_ACTION.search(sentence))
        if has_action and not promotional and not result.action_required:
            result.action_required = True
            result.action_evidence = _evidence(sentence)
        dates = find_dates(sentence, received_local)
        if not dates:
            continue
        exact = next((d for d in dates if d.precision != "vague"), None)
        is_deadline = bool(_DEADLINE.search(sentence))
        is_invite = bool(invite and sentence == sentences[0])
        is_event = bool(_EVENT.search(sentence)) or is_invite
        if is_event and is_deadline and not is_invite and find_times(sentence)[0] is None:
            # "Registration for the conference closes on Dec 10": the date belongs to the
            # deadline, not to the conference. Only a stated time makes it an event as well.
            is_event = False

        if is_event and exact and exact.precision == "date" and not (promotional and not invite):
            start_t, end_t = find_times(sentence)
            kind = (
                "interview" if re.search(r"\binterview\b", sentence, re.I)
                else "appointment" if re.search(r"\bappointment\b", sentence, re.I)
                else "meeting" if re.search(r"\b(meeting|call|teams|zoom|meet)\b", sentence, re.I)
                else "event"
            )  # fmt: skip
            title = (
                invite.group(1) if invite and sentence == sentences[0] else subj
            ) or kind.title()
            starts = _to_dt(exact.day, start_t or time(0, 0), tz)
            ends = (
                _to_dt(exact.day, end_t, tz)
                if end_t
                else (starts + timedelta(hours=1) if start_t else None)
            )
            loc_m = _LOCATION.search(body) or _LOCATION.search(sentence)
            location = loc_m.group(1).strip()[:120] if loc_m else None
            if location is None and _ONLINE.search(body):
                location = "Online"
            confidence = min(
                0.9, exact.confidence + (0.05 if start_t else -0.1) + (0.05 if invite else 0)
            )
            key = f"{norm_title(title)}|{exact.day}"
            if key not in seen_events:
                seen_events.add(key)
                result.events.append(
                    RuleEvent(
                        title=title[:200],
                        kind=kind,
                        starts_at=starts,
                        ends_at=ends if ends and ends >= starts else None,
                        all_day=start_t is None,
                        location=location,
                        evidence=_evidence(sentence),
                        confidence=round(confidence, 2),
                    )
                )
            if not is_deadline:
                continue

        if is_deadline and not promotional:
            when = exact or dates[0]
            category = category_for(sentence)
            title = task_title(sentence, category, subj)
            start_t, _ = find_times(sentence)
            if when.precision == "date":
                due_at, precision = (
                    _to_dt(when.day, start_t, tz),
                    ("datetime" if start_t else "date"),
                )
            elif when.precision == "week":
                due_at, precision = _to_dt(when.day, None, tz), "week"
            else:
                due_at, precision = None, "vague"
            confidence = when.confidence - (0.15 if precision == "vague" else 0)
            if "CATEGORY_UPDATES" in gmail_labels:
                confidence -= 0.1  # automated mail: still useful (bills), less often a real task
            key = norm_title(title)
            if key in seen_tasks:
                continue
            seen_tasks.add(key)
            result.action_required = True
            result.action_evidence = result.action_evidence or _evidence(sentence)
            result.tasks.append(
                RuleTask(
                    title=title,
                    description=None,
                    category=category,
                    due_at=due_at,
                    due_precision=precision,
                    due_text=when.text[:200],
                    evidence=_evidence(sentence),
                    confidence=round(max(0.1, min(0.9, confidence)), 2),
                )
            )
        if len(result.tasks) >= 5 and len(result.events) >= 5:
            break
    result.tasks = result.tasks[:5]
    result.events = result.events[:5]
    return result
