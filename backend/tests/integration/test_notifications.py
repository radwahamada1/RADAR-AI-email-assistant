from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import JobApplication, Task, UserPreferences
from app.services.notifications import generate_reminders
from tests.fakes.google import FakeGoogle
from tests.integration.test_sync_flow import auth, sign_in

pytestmark = pytest.mark.integration
Factory = async_sessionmaker[AsyncSession]


async def user_id(client: httpx.AsyncClient, token: str) -> uuid.UUID:
    r = await client.get("/api/v1/me", headers=auth(token))
    return uuid.UUID(r.json()["id"])


async def test_reminders_are_generated_once_listed_and_acknowledged(
    client: httpx.AsyncClient, google: FakeGoogle, session_factory: Factory
):
    alice = await sign_in(client)
    uid = await user_id(client, alice)
    google.id_token_overrides = {"sub": "2000000000002", "email": "bob@example.com", "name": "Bob"}
    bob = await sign_in(client)
    bob_id = await user_id(client, bob)
    now = datetime.now(UTC)
    async with session_factory() as s:
        s.add_all(
            [
                Task(
                    user_id=uid,
                    title="Send report",
                    status="confirmed",
                    due_at=now + timedelta(hours=3),
                    due_precision="datetime",
                    dedup_key="a",
                ),
                Task(
                    user_id=uid,
                    title="Vague",
                    status="confirmed",
                    due_at=now + timedelta(hours=3),
                    due_precision="vague",
                    dedup_key="b",
                ),
                Task(
                    user_id=uid,
                    title="Far",
                    status="confirmed",
                    due_at=now + timedelta(days=5),
                    due_precision="date",
                    dedup_key="c",
                ),
                Task(
                    user_id=uid,
                    title="Done",
                    status="done",
                    due_at=now + timedelta(hours=2),
                    due_precision="datetime",
                    dedup_key="d",
                ),
                JobApplication(
                    user_id=uid,
                    company="Northwind",
                    status="interviewing",
                    next_interview_at=now + timedelta(hours=20),
                    match_key="northwind",
                ),
                Task(
                    user_id=bob_id,
                    title="Bob task",
                    status="confirmed",
                    due_at=now + timedelta(hours=1),
                    due_precision="datetime",
                    dedup_key="e",
                ),
                UserPreferences(user_id=bob_id, notifications_enabled=False),
            ]
        )
        await s.commit()
    async with session_factory() as s:
        assert await generate_reminders(s) == 2
        assert await generate_reminders(s) == 0  # deduplicated
        await s.commit()

    items = (await client.get("/api/v1/notifications", headers=auth(alice))).json()["items"]
    assert sorted(i["kind"] for i in items) == ["interview", "task_due"]
    assert any("Send report" in i["body"] for i in items)
    assert (await client.get("/api/v1/notifications", headers=auth(bob))).json()["items"] == []
    # Bob cannot acknowledge Alice's notifications
    r = await client.post(
        "/api/v1/notifications/ack", json={"ids": [i["id"] for i in items]}, headers=auth(bob)
    )
    assert r.json()["acknowledged"] == 0
    r = await client.post(
        "/api/v1/notifications/ack", json={"ids": [i["id"] for i in items]}, headers=auth(alice)
    )
    assert r.json()["acknowledged"] == 2
    assert (await client.get("/api/v1/notifications", headers=auth(alice))).json()["items"] == []
