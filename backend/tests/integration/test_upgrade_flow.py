"""Upgrade features end-to-end against fake Google (no AI key, like the user's install):
rule extraction → tasks/calendar/notifications → triage approvals → bulk actions → cleanup."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.google_oauth.client import GMAIL_MODIFY, GMAIL_READONLY
from app.main import build_vault
from app.services import triage
from app.services.google_access import TOKEN_CACHE, AccessTokenCache, GoogleAccess
from app.workers.jobs.gmail import gmail_periodic_tasks, register_gmail_handlers
from app.workers.runner import HandlerRegistry, Worker
from tests.fakes.gmail import FakeGmail, install_fake_gmail, message
from tests.fakes.google import FakeGoogle
from tests.integration.conftest import google_settings
from tests.integration.test_sync_flow import auth, drain, sign_in

pytestmark = pytest.mark.integration
Factory = async_sessionmaker[AsyncSession]

NOW = datetime.now(UTC)
RECENT_MS = int(time.time() * 1000) - 3_600_000  # an hour ago
OLD_MS = int((NOW - timedelta(days=40)).timestamp() * 1000)
DEADLINE = NOW + timedelta(days=12)
MEETING = NOW + timedelta(days=3)


def _spell(d: datetime) -> str:
    return f"{d:%B} {d.day}"


MAILBOX: list[tuple[str, str, str, int, list[str] | None]] = [
    (
        "reg1",
        "AI Conference 2026",
        f"Hello,\nRegistration for the AI conference closes on {_spell(DEADLINE)}.\nSee you there.",
        RECENT_MS,
        ["INBOX", "UNREAD", "IMPORTANT"],
    ),
    (
        "reg2",  # a reminder repeating the same deadline: must not create a second task
        "Reminder: AI Conference 2026",
        f"Last chance! Registration for the AI conference closes on {_spell(DEADLINE)}.",
        RECENT_MS + 1000,
        None,
    ),
    (
        "mtg1",
        "Project kickoff",
        f"Our project kickoff meeting is on {_spell(MEETING)} at 3:00 PM.\nLocation: Room 210",
        RECENT_MS + 2000,
        None,
    ),
    (
        "promo1",
        "Black Friday",
        f"Sale ends {_spell(DEADLINE)}! Register now.",
        OLD_MS,
        ["INBOX", "CATEGORY_PROMOTIONS"],
    ),
    (
        "promo2",  # starred promotion: protected from cleanup
        "Coupon you saved",
        "Your coupon.",
        OLD_MS + 1000,
        ["INBOX", "CATEGORY_PROMOTIONS", "STARRED"],
    ),
    (
        "promo3",
        "Weekly deals",
        "Deals of the week.",
        OLD_MS + 2000,
        ["INBOX", "CATEGORY_PROMOTIONS"],
    ),
]


def install(google: FakeGoogle) -> FakeGmail:
    fake = install_fake_gmail(google.router)
    for gid, subject, body, ms, labels in MAILBOX:
        fake.add(
            message(gid, subject=subject, text=body, internal_ms=ms, labels=labels),
            record_history=False,
        )
    return fake


@pytest.fixture
def gmail(google: FakeGoogle) -> FakeGmail:
    return install(google)


@pytest.fixture
async def worker(session_factory: Factory) -> AsyncIterator[Worker]:
    TOKEN_CACHE._tokens.clear()
    settings = google_settings(sync_page_size=10)  # no AI key: rules must do the work
    async with httpx.AsyncClient() as http:
        registry = HandlerRegistry()
        access = GoogleAccess(settings, http, build_vault(settings), cache=AccessTokenCache())
        register_gmail_handlers(registry, settings, access, None)
        yield Worker(
            session_factory=session_factory,
            registry=registry,
            periodic=gmail_periodic_tasks(settings),
        )


async def rows(factory: Factory, sql: str, **params: Any) -> list[Any]:
    async with factory() as s:
        return list((await s.execute(text(sql), params)).all())


async def setup(client: httpx.AsyncClient, worker: Worker) -> dict[str, str]:
    token = await sign_in(client)
    await drain(worker)
    return auth(token)


async def test_rules_create_tasks_events_flags_and_notifications_without_ai(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    h = await setup(client, worker)

    tasks = (await client.get("/api/v1/tasks", headers=h)).json()["items"]
    assert [t["title"] for t in tasks] == ["Register for AI conference"]  # deduped across emails
    t = tasks[0]
    assert t["category"] == "registration"
    assert t["origin"] == "rules"
    assert t["due_precision"] == "date"
    assert t["due_at"].startswith(DEADLINE.date().isoformat())
    assert t["remind_at"] is not None  # suggested reminder date
    assert t["status"] == "confirmed"  # confident, exact date, important email → auto-added
    # Linked to one of the two emails (sync processes newest first): never duplicated.
    assert t["source_subject"] in ("AI Conference 2026", "Reminder: AI Conference 2026")

    start = (NOW - timedelta(days=1)).isoformat()
    end = (NOW + timedelta(days=30)).isoformat()
    cal = (
        await client.get("/api/v1/calendar", params={"start": start, "end": end}, headers=h)
    ).json()
    assert [(e["title"], e["kind"], e["location"]) for e in cal["entries"]] == [
        ("Project kickoff", "meeting", "Room 210")
    ]
    assert cal["entries"][0]["starts_at"].endswith("15:00:00Z")
    assert [d["title"] for d in cal["deadlines"]] == ["Register for AI conference"]

    flags = {
        r[0]: (r[1], r[2], r[3])
        for r in await rows(
            session_factory,
            "SELECT gmail_message_id, action_required, priority_level, rules_version FROM emails",
        )
    }
    assert flags["reg1"][0] is True and flags["reg1"][1] in ("high", "critical")
    assert flags["promo1"][0] is False  # promotions never become tasks
    assert all(v[2] == "rules.v1" for v in flags.values())

    center = (await client.get("/api/v1/notifications/center", headers=h)).json()
    categories = sorted({n["category"] for n in center["items"]})
    assert "task" in categories and "event" in categories
    assert center["unread"] == len(center["items"]) > 0
    # Old promotional mail never produces notifications.
    assert not any("Black Friday" in n["body"] for n in center["items"])


async def test_notification_center_read_dismiss_and_badge_count(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker
):
    h = await setup(client, worker)
    center = (await client.get("/api/v1/notifications/center", headers=h)).json()
    first = center["items"][0]["id"]
    total = center["unread"]

    r = (await client.post("/api/v1/notifications/read", json={"ids": [first]}, headers=h)).json()
    assert r == {"changed": 1, "unread": total - 1}
    assert (await client.get("/api/v1/notifications/unread-count", headers=h)).json() == {
        "unread": total - 1
    }
    r = (
        await client.post(
            "/api/v1/notifications/read", json={"ids": [first], "unread": True}, headers=h
        )
    ).json()
    assert r["unread"] == total
    r = (await client.post("/api/v1/notifications/dismiss", json={"all": True}, headers=h)).json()
    assert r == {"changed": total, "unread": 0}
    assert (await client.get("/api/v1/notifications/center", headers=h)).json()["items"] == []
    # Desktop popups: dismissed items are not shown later.
    assert (await client.get("/api/v1/notifications", headers=h)).json()["items"] == []


async def test_task_and_calendar_editing_and_tombstones(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    h = await setup(client, worker)
    task = (await client.get("/api/v1/tasks", headers=h)).json()["items"][0]
    edited = (
        await client.patch(
            f"/api/v1/tasks/{task['id']}",
            json={"title": "Register (team)", "category": "event"},
            headers=h,
        )
    ).json()
    assert edited["user_edited"] is True and edited["category"] == "event"
    assert (await client.delete(f"/api/v1/tasks/{task['id']}", headers=h)).status_code == 204
    # Extracted tasks become dismissed tombstones, so re-processing cannot bring them back.
    status = await rows(session_factory, "SELECT status FROM tasks WHERE id = :i", i=task["id"])
    assert status == [("dismissed",)]

    start, end = (NOW - timedelta(days=1)).isoformat(), (NOW + timedelta(days=30)).isoformat()
    entry = (
        await client.get("/api/v1/calendar", params={"start": start, "end": end}, headers=h)
    ).json()["entries"][0]
    moved = (
        await client.patch(
            f"/api/v1/calendar/{entry['id']}",
            json={"location": "Room 9", "status": "confirmed"},
            headers=h,
        )
    ).json()
    assert moved["location"] == "Room 9" and moved["status"] == "confirmed"
    bad = await client.patch(
        f"/api/v1/calendar/{entry['id']}",
        json={"ends_at": (NOW - timedelta(days=5)).isoformat()},
        headers=h,
    )
    assert bad.status_code == 400
    manual = await client.post(
        "/api/v1/calendar",
        json={
            "title": "Dentist",
            "starts_at": (NOW + timedelta(days=2)).isoformat(),
            "kind": "appointment",
        },
        headers=h,
    )
    assert manual.status_code == 201 and manual.json()["origin"] == "manual"
    assert (await client.delete(f"/api/v1/calendar/{entry['id']}", headers=h)).status_code == 204
    titles = [
        e["title"]
        for e in (
            await client.get("/api/v1/calendar", params={"start": start, "end": end}, headers=h)
        ).json()["entries"]
    ]
    assert titles == ["Dentist"]


async def test_bulk_actions_need_inbox_permission_then_sync_with_gmail(
    client: httpx.AsyncClient,
    google: FakeGoogle,
    gmail: FakeGmail,
    worker: Worker,
    session_factory: Factory,
):
    h = await setup(client, worker)
    ids = [
        r[0]
        for r in await rows(
            session_factory, "SELECT id::text FROM emails ORDER BY gmail_message_id"
        )
    ]

    denied = await client.post(
        "/api/v1/emails/bulk", json={"action": "mark_read", "email_ids": ids[:2]}, headers=h
    )
    assert denied.status_code == 403 and denied.json()["code"] == "scope_required"
    assert gmail.modify_calls == []  # nothing reached Gmail
    # Local-only action works without the permission.
    ok = await client.post(
        "/api/v1/emails/bulk", json={"action": "dismiss_suggestions", "email_ids": ids}, headers=h
    )
    assert ok.status_code == 200

    google.scope = f"openid email profile {GMAIL_READONLY} {GMAIL_MODIFY}"
    h = auth(await sign_in(client))  # reconnect with the "manage" permission
    caps = (await client.get("/api/v1/capabilities", headers=h)).json()
    assert caps["can_manage_inbox"] is True

    r = (
        await client.post(
            "/api/v1/emails/bulk", json={"action": "mark_read", "email_ids": ids}, headers=h
        )
    ).json()
    assert r["applied"] == len(ids) and r["failed"] == 0
    assert gmail.modify_calls[-1]["removeLabelIds"] == ["UNREAD"]
    unread = await rows(session_factory, "SELECT count(*) FROM emails WHERE is_unread")
    assert unread == [(0,)]

    # Select-all by filter: every promotion, then Trash (never permanent deletion).
    r = (
        await client.post(
            "/api/v1/emails/bulk",
            json={"action": "trash", "filter": {"gmail_category": "promotions"}},
            headers=h,
        )
    ).json()
    assert r["applied"] == 3
    assert {c["op"] for c in gmail.modify_calls if "op" in c} == {"trash"}
    listed = (
        await client.get("/api/v1/emails", params={"gmail_category": "promotions"}, headers=h)
    ).json()
    assert listed["items"] == []

    labelled = (
        await client.post(
            "/api/v1/emails/bulk",
            json={"action": "add_label", "email_ids": ids[:1], "label": "RADAR/Review"},
            headers=h,
        )
    ).json()
    assert labelled["applied"] == 1 and any(lab["name"] == "RADAR/Review" for lab in gmail.labels)


async def test_cleanup_is_opt_in_protects_important_mail_and_can_be_undone(
    client: httpx.AsyncClient,
    google: FakeGoogle,
    gmail: FakeGmail,
    worker: Worker,
    session_factory: Factory,
):
    google.scope = f"openid email profile {GMAIL_READONLY} {GMAIL_MODIFY}"
    h = await setup(client, worker)
    prefs = (await client.get("/api/v1/preferences", headers=h)).json()
    assert prefs["cleanup_enabled"] is False  # opt-in by default

    preview = (await client.get("/api/v1/cleanup/preview", headers=h)).json()
    assert preview["enabled"] is False
    assert {s["subject"] for s in preview["sample"]} == {"Black Friday", "Weekly deals"}
    assert preview["protected"] == 1  # the starred coupon
    assert gmail.modify_calls == []  # preview changes nothing

    await client.patch(
        "/api/v1/preferences",
        json={
            "cleanup_enabled": True,
            "cleanup_categories": ["promotions"],
            "cleanup_older_than_days": 30,
        },
        headers=h,
    )
    run = (await client.post("/api/v1/cleanup/run", headers=h)).json()
    assert run["trashed"] == 2 and run["status"] == "completed" and run["can_undo"] is True
    assert "TRASH" in gmail.messages["promo1"]["labelIds"]
    assert "TRASH" not in gmail.messages["promo2"]["labelIds"]  # starred: protected
    assert "TRASH" not in gmail.messages["reg1"]["labelIds"]

    undone = (await client.post(f"/api/v1/cleanup/runs/{run['id']}/undo", headers=h)).json()
    assert undone["status"] == "undone"
    assert "TRASH" not in gmail.messages["promo1"]["labelIds"]
    assert "INBOX" in gmail.messages["promo1"]["labelIds"]
    history = (await client.get("/api/v1/cleanup/runs", headers=h)).json()
    assert [r["status"] for r in history] == ["undone"]
    again = await client.post(f"/api/v1/cleanup/runs/{run['id']}/undo", headers=h)
    assert again.status_code == 400


async def test_low_priority_mail_needs_approval_before_anything_changes(
    client: httpx.AsyncClient, google: FakeGoogle, worker: Worker, session_factory: Factory
):
    google.scope = f"openid email profile {GMAIL_READONLY} {GMAIL_MODIFY}"
    fake = install_fake_gmail(google.router)
    week_ago = int((NOW - timedelta(days=7)).timestamp() * 1000)
    for i in range(12):
        fake.add(
            message(
                f"n{i}",
                subject=f"Newsletter {i}",
                text="Weekly digest. Unsubscribe.",
                internal_ms=week_ago + i,
            ),
            record_history=False,
        )
    h = await setup(client, worker)
    async with session_factory() as s, s.begin():  # make every email low priority
        await s.execute(text("UPDATE emails SET priority_level = 'low'"))
    async with session_factory() as s, s.begin():
        created = await triage.run_for_all(s)
    assert created == 1
    assert fake.modify_calls == []  # suggestion only: nothing changed yet

    pending = (await client.get("/api/v1/actions", headers=h)).json()["items"]
    assert len(pending) == 1 and pending[0]["action_type"] == "archive_emails"
    assert pending[0]["preview"]["count"] == 12
    notes = (await client.get("/api/v1/notifications/center", headers=h)).json()["items"]
    assert any(n["category"] == "suggestion" for n in notes)

    # A second pass while one is pending creates nothing new.
    async with session_factory() as s, s.begin():
        assert await triage.run_for_all(s) == 0

    # Mail changes after the suggestion was made: one email now asks for action. It must be
    # skipped at approval time even though it is in the frozen list.
    async with session_factory() as s, s.begin():
        await s.execute(
            text("UPDATE emails SET action_required = true WHERE gmail_message_id = 'n0'")
        )
    bad = await client.post(
        f"/api/v1/actions/{pending[0]['id']}/approve", json={"args_hash": "0" * 64}, headers=h
    )
    assert bad.status_code == 409 and fake.modify_calls == []
    ok = await client.post(
        f"/api/v1/actions/{pending[0]['id']}/approve",
        json={"args_hash": pending[0]["args_hash"]},
        headers=h,
    )
    assert ok.status_code == 200 and ok.json()["status"] == "executed"
    assert ok.json()["result"]["applied"] == 11
    assert ok.json()["result"]["skipped_changed"] == 1
    assert "INBOX" in fake.messages["n0"]["labelIds"]  # changed since: left alone
    assert all("INBOX" not in m["labelIds"] for gid, m in fake.messages.items() if gid != "n0")


async def test_backfill_recreates_items_without_notifying_about_old_mail(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    h = await setup(client, worker)
    # Simulate mail synced before the extractor existed.
    async with session_factory() as s, s.begin():
        await s.execute(text("DELETE FROM notifications"))
        await s.execute(text("DELETE FROM tasks"))
        await s.execute(text("DELETE FROM calendar_entries"))
        await s.execute(text("UPDATE emails SET rules_version = NULL"))
    backfill = next(t for t in worker.periodic if t.name == "rules.backfill")
    async with session_factory() as s, s.begin():
        await backfill.fn(s)
    await drain(worker)

    assert [t["title"] for t in (await client.get("/api/v1/tasks", headers=h)).json()["items"]] == [
        "Register for AI conference"
    ]
    assert await rows(session_factory, "SELECT count(*) FROM calendar_entries") == [(1,)]
    # Mail the user already has does not raise "new task/event/important email" notifications.
    assert (await client.get("/api/v1/notifications/unread-count", headers=h)).json() == {
        "unread": 0
    }
    pending = await rows(session_factory, "SELECT count(*) FROM emails WHERE rules_version IS NULL")
    assert pending == [(0,)]


async def test_urgency_follows_the_clock(
    client: httpx.AsyncClient, gmail: FakeGmail, worker: Worker, session_factory: Factory
):
    await setup(client, worker)

    async def urgent_ids() -> set[str]:
        return {
            r[0]
            for r in await rows(session_factory, "SELECT gmail_message_id FROM emails WHERE urgent")
        }

    assert "reg1" not in await urgent_ids() and "reg2" not in await urgent_ids()  # 12 days away
    async with session_factory() as s, s.begin():
        await triage.refresh_urgency(s, now=DEADLINE - timedelta(days=1))
    linked = await urgent_ids()
    assert linked & {"reg1", "reg2"}  # the email linked to the deadline is now urgent
    async with session_factory() as s, s.begin():
        await triage.refresh_urgency(s, now=DEADLINE + timedelta(days=1))
    assert not (await urgent_ids()) & {"reg1", "reg2"}  # the deadline passed


async def test_deadlines_that_already_passed_do_not_become_tasks(
    client: httpx.AsyncClient, google: FakeGoogle, worker: Worker
):
    fake = install_fake_gmail(google.router)
    past = NOW - timedelta(days=20)
    fake.add(
        message(
            "old1",
            subject="Old registration",
            text=f"Registration for the spring workshop closes on {_spell(past + timedelta(days=5))}.",
            internal_ms=int(past.timestamp() * 1000),
        ),
        record_history=False,
    )
    h = await setup(client, worker)
    assert (await client.get("/api/v1/tasks", headers=h)).json()["items"] == []
