"""Notifications module tests — N-1 through N-3."""
import pytest
import pytest_asyncio
from collections.abc import AsyncGenerator
from uuid import uuid4

from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy import select

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.notifications.models import Notification
from app.modules.notifications import service as notif_service

SQLITE_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine(SQLITE_URL, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def _register(client: AsyncClient, email: str = "alice@example.com") -> dict:  # type: ignore[type-arg]
    resp = await client.post("/api/v1/auth/register", json={"email": email, "password": "secret123"})
    assert resp.status_code == 201
    return resp.json()


@pytest.mark.asyncio
async def test_n1_notifications_created_for_group_members(db_session: AsyncSession) -> None:
    """N-1: create_notifications_for_message creates rows for all recipients except sender."""
    sender_id = uuid4().hex
    member_ids = [uuid4().hex, uuid4().hex, uuid4().hex]
    message_id = uuid4().hex
    all_participants = [sender_id] + member_ids

    notifications = await notif_service.create_notifications_for_message(
        db=db_session,
        message_id=message_id,
        scope_type="group",
        scope_id=uuid4().hex,
        sender_id=sender_id,
        recipient_ids=all_participants,
    )
    await db_session.commit()

    # Only member_ids get notifications (not the sender)
    assert len(notifications) == len(member_ids)
    notified_users = {n.user_id for n in notifications}
    assert notified_users == set(member_ids)
    assert sender_id not in notified_users

    # Verify rows exist in DB
    result = await db_session.execute(
        select(Notification).where(Notification.message_id == message_id)
    )
    db_rows = result.scalars().all()
    assert len(db_rows) == len(member_ids)


@pytest.mark.asyncio
async def test_n2_list_notifications(client: AsyncClient, db_session: AsyncSession) -> None:
    """N-2: GET /api/v1/notifications → 200, unread_count correct."""
    data = await _register(client)
    token = data["token"]["access_token"]
    user_id = data["user"]["user_id"]

    # Create 3 notifications for this user (2 unread, 1 read)
    for i in range(3):
        notif = Notification(
            user_id=user_id,
            message_id=uuid4().hex,
            scope_type="group",
            scope_id=uuid4().hex,
            is_read=(i == 0),
        )
        db_session.add(notif)
    await db_session.commit()

    resp = await client.get(
        "/api/v1/notifications",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["notifications"]) == 3
    assert body["unread_count"] == 2


@pytest.mark.asyncio
async def test_n3_mark_notification_as_read(client: AsyncClient, db_session: AsyncSession) -> None:
    """N-3: PATCH /api/v1/notifications/{id} → 200, is_read = True in DB."""
    data = await _register(client)
    token = data["token"]["access_token"]
    user_id = data["user"]["user_id"]

    notif = Notification(
        user_id=user_id,
        message_id=uuid4().hex,
        scope_type="channel",
        scope_id=uuid4().hex,
        is_read=False,
    )
    db_session.add(notif)
    await db_session.commit()
    await db_session.refresh(notif)

    resp = await client.patch(
        f"/api/v1/notifications/{notif.notification_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_read"] is True

    # Verify in DB
    await db_session.refresh(notif)
    assert notif.is_read is True
