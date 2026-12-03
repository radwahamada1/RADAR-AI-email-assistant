"""Rule-based deadline / event / action extraction (no LLM)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.services.rule_extraction import dedup_key, extract, find_dates

NOV_28 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def test_brief_example_registration_deadline() -> None:
    r = extract(
        subject="AI Conference 2026",
        text="Hello,\nRegistration for the AI conference closes on December 10.\nSee you there.",
        received=NOV_28,
    )
    assert len(r.tasks) == 1
    t = r.tasks[0]
    assert t.title == "Register for AI conference"
    assert t.category == "registration"
    assert t.due_at == datetime(2026, 12, 10, 23, 59, tzinfo=UTC)
    assert t.due_precision == "date"
    assert t.due_text == "December 10"
    assert "closes on December 10" in t.evidence
    assert r.action_required is True
    assert r.events == []  # the date belongs to the deadline, not to "the conference"


def test_year_is_inferred_from_the_email_date() -> None:
    jan = datetime(2027, 1, 5, tzinfo=UTC)
    late = extract(
        subject="Invoice", text="Payment of the invoice is due December 30.", received=jan
    )
    assert (
        late.tasks[0].due_at is not None and late.tasks[0].due_at.date().isoformat() == "2026-12-30"
    )
    ahead = extract(subject="Fees", text="Tuition payment is due March 3.", received=jan)
    assert (
        ahead.tasks[0].due_at is not None
        and ahead.tasks[0].due_at.date().isoformat() == "2027-03-03"
    )
    explicit = extract(subject="x", text="Submit the form by 15 January 2028.", received=jan)
    assert explicit.tasks[0].due_at is not None and explicit.tasks[0].due_at.year == 2028


def test_numeric_dates_are_ambiguous_and_never_exact() -> None:
    r = extract(subject="Docs", text="Please submit your documents by 10/12.", received=NOV_28)
    assert r.tasks and r.tasks[0].due_at is None
    assert r.tasks[0].due_precision == "vague"
    assert r.tasks[0].confidence < 0.5


def test_event_with_time_becomes_a_timed_entry() -> None:
    r = extract(
        subject="Interview invitation",
        text="Your interview is scheduled for December 2 at 3:00 PM.\nLocation: Building 4, Room 210",
        received=NOV_28,
    )
    assert len(r.events) == 1
    e = r.events[0]
    assert e.kind == "interview"
    assert e.starts_at == datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
    assert e.ends_at == datetime(2026, 12, 2, 16, 0, tzinfo=UTC)
    assert e.all_day is False
    assert e.location == "Building 4, Room 210"
    assert r.tasks == []  # an event is not a deadline


def test_time_range_and_online_location() -> None:
    r = extract(
        subject="Team sync",
        text="Team meeting on Dec 3 from 2-3pm. Join at https://zoom.us/j/123",
        received=NOV_28,
    )
    e = r.events[0]
    assert (e.starts_at.hour, e.ends_at.hour if e.ends_at else None) == (14, 15)
    assert e.location == "Online"
    assert e.kind == "meeting"


def test_google_calendar_invitation_subject() -> None:
    r = extract(
        subject="Invitation: Project sync @ Wed Dec 10, 2026 2pm - 3pm (UTC)",
        text="You have been invited to the following event.",
        received=NOV_28,
    )
    assert r.events and r.events[0].title == "Project sync"
    assert r.events[0].starts_at == datetime(2026, 12, 10, 14, 0, tzinfo=UTC)


def test_promotions_never_create_tasks_or_events() -> None:
    r = extract(
        subject="Black Friday",
        text="Our sale ends December 10! Register now for the webinar on December 5.",
        received=NOV_28,
        gmail_labels=["CATEGORY_PROMOTIONS", "INBOX"],
    )
    assert r.tasks == [] and r.events == [] and r.action_required is False


def test_quoted_previous_message_is_ignored() -> None:
    r = extract(
        subject="Re: report",
        text="Thanks, got it.\n\nOn Mon, Nov 23, 2026 at 10:00 Ana wrote:\n> The report is due December 1.",
        received=NOV_28,
    )
    assert r.tasks == []


def test_action_request_without_a_date() -> None:
    r = extract(
        subject="Contract", text="Could you please review the attached contract?", received=NOV_28
    )
    assert r.action_required is True
    assert r.tasks == []
    assert r.action_evidence and "review the attached contract" in r.action_evidence


def test_relative_dates_resolve_against_the_email_date_with_low_confidence() -> None:
    dates = find_dates("The deadline is tomorrow.", NOV_28.date())
    assert dates[0].day.isoformat() == "2026-11-29"
    assert dates[0].confidence < 0.85


def test_codes_are_masked_in_evidence() -> None:
    r = extract(
        subject="Verify",
        text="Submit code 482913 by December 10, your verification code.",
        received=NOV_28,
    )
    assert r.tasks and "482913" not in r.tasks[0].evidence


def test_repeated_reminders_share_a_dedup_key() -> None:
    first = extract(
        subject="AI Conference",
        text="Registration for the AI conference closes on December 10.",
        received=NOV_28,
    )
    second = extract(
        subject="Reminder: AI Conference",
        text="Last chance! Registration for the AI conference closes on December 10.",
        received=datetime(2026, 12, 8, tzinfo=UTC),
    )
    k1 = dedup_key("t", first.tasks[0].title, first.tasks[0].due_at, "email-1")
    k2 = dedup_key("t", second.tasks[0].title, second.tasks[0].due_at, "email-2")
    assert k1 == k2
    assert dedup_key("t", "Reply", None, "email-1") != dedup_key("t", "Reply", None, "email-2")
