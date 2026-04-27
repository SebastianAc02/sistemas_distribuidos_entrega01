"""Messaging module tests — M-1 through M-7, M-11."""
import pytest
import pytest_asyncio
from collections.abc import AsyncGenerator

from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy import select

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.notifications.models import Notification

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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _register(client: AsyncClient, email: str) -> dict:  # type: ignore[type-arg]
    resp = await client.post("/api/v1/auth/register", json={"email": email, "password": "secret123"})
    assert resp.status_code == 201
    return resp.json()


def _auth(token: str) -> dict:  # type: ignore[type-arg]
    return {"Authorization": f"Bearer {token}"}


async def _create_group_with_member(
    client: AsyncClient,
    admin_token: str,
    member_user_id: str,
    group_name: str = "Team",
) -> str:
    resp = await client.post("/api/v1/groups", json={"name": group_name}, headers=_auth(admin_token))
    assert resp.status_code == 201
    group_id = resp.json()["group_id"]
    resp = await client.post(
        f"/api/v1/groups/{group_id}/members",
        json={"user_id": member_user_id},
        headers=_auth(admin_token),
    )
    assert resp.status_code == 201
    return group_id


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_m1_send_message_to_group(client: AsyncClient) -> None:
    """M-1: Send message to group → 201."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    group_id = await _create_group_with_member(client, alice["token"]["access_token"], bob["user"]["user_id"])

    resp = await client.post(
        "/api/v1/messages",
        json={"scope_type": "group", "scope_id": group_id, "body": "Hello group!"},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["scope_type"] == "group"
    assert body["scope_id"] == group_id
    assert body["body"] == "Hello group!"


@pytest.mark.asyncio
async def test_m2_send_message_non_member(client: AsyncClient) -> None:
    """M-2: Send message to group as non-member → 403."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")

    resp = await client.post("/api/v1/groups", json={"name": "Private"}, headers=_auth(alice["token"]["access_token"]))
    group_id = resp.json()["group_id"]

    resp = await client.post(
        "/api/v1/messages",
        json={"scope_type": "group", "scope_id": group_id, "body": "Intrusion"},
        headers=_auth(bob["token"]["access_token"]),
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_m3_send_message_to_channel(client: AsyncClient) -> None:
    """M-3: Send message to channel → 201."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    group_id = await _create_group_with_member(client, alice["token"]["access_token"], bob["user"]["user_id"])

    ch_resp = await client.post(
        f"/api/v1/groups/{group_id}/channels",
        json={"name": "general"},
        headers=_auth(alice["token"]["access_token"]),
    )
    channel_id = ch_resp.json()["channel_id"]

    resp = await client.post(
        "/api/v1/messages",
        json={"scope_type": "channel", "scope_id": channel_id, "body": "Hello channel!"},
        headers=_auth(bob["token"]["access_token"]),
    )
    assert resp.status_code == 201
    assert resp.json()["scope_type"] == "channel"


@pytest.mark.asyncio
async def test_m4_list_messages_pagination(client: AsyncClient) -> None:
    """M-4: List messages with pagination → 200, correct page/size."""
    alice = await _register(client, "alice@example.com")
    resp = await client.post("/api/v1/groups", json={"name": "Solo"}, headers=_auth(alice["token"]["access_token"]))
    group_id = resp.json()["group_id"]

    # Send 5 messages
    for i in range(5):
        await client.post(
            "/api/v1/messages",
            json={"scope_type": "group", "scope_id": group_id, "body": f"msg {i}"},
            headers=_auth(alice["token"]["access_token"]),
        )

    # Page 1, size 3
    resp = await client.get(
        "/api/v1/messages",
        params={"scope_type": "group", "scope_id": group_id, "page": 1, "size": 3},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 3

    # Page 2, size 3 — remaining 2
    resp = await client.get(
        "/api/v1/messages",
        params={"scope_type": "group", "scope_id": group_id, "page": 2, "size": 3},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 2


@pytest.mark.asyncio
async def test_m5_initiate_dm_shared_group(client: AsyncClient) -> None:
    """M-5: Initiate DM (shared group) → 201 or 200 if exists."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    await _create_group_with_member(client, alice["token"]["access_token"], bob["user"]["user_id"])

    # First request → 201
    resp = await client.post(
        "/api/v1/direct-conversations",
        json={"recipient_id": bob["user"]["user_id"]},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "pending"

    # Second request (same pair) → 200
    resp2 = await client.post(
        "/api/v1/direct-conversations",
        json={"recipient_id": bob["user"]["user_id"]},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp2.status_code == 200


@pytest.mark.asyncio
async def test_m6_initiate_dm_no_shared_group(client: AsyncClient) -> None:
    """M-6: Initiate DM (no shared group) → 403."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")

    resp = await client.post(
        "/api/v1/direct-conversations",
        json={"recipient_id": bob["user"]["user_id"]},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_m7_accept_dm_request(client: AsyncClient) -> None:
    """M-7: Accept DM request → 200, status = accepted."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    await _create_group_with_member(client, alice["token"]["access_token"], bob["user"]["user_id"])

    req_resp = await client.post(
        "/api/v1/direct-conversations",
        json={"recipient_id": bob["user"]["user_id"]},
        headers=_auth(alice["token"]["access_token"]),
    )
    request_id = req_resp.json()["request_id"]

    resp = await client.post(
        f"/api/v1/direct-conversations/{request_id}/accept",
        headers=_auth(bob["token"]["access_token"]),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "accepted"
    assert resp.json()["conversation_id"] is not None


@pytest.mark.asyncio
async def test_m11_update_receipt_read(client: AsyncClient, db_session: AsyncSession) -> None:
    """M-11: Update receipt to 'read' → 200, read_at set in DB."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    group_id = await _create_group_with_member(client, alice["token"]["access_token"], bob["user"]["user_id"])

    msg_resp = await client.post(
        "/api/v1/messages",
        json={"scope_type": "group", "scope_id": group_id, "body": "Read me"},
        headers=_auth(alice["token"]["access_token"]),
    )
    message_id = msg_resp.json()["message_id"]

    resp = await client.post(
        f"/api/v1/messages/{message_id}/receipts",
        json={"status": "read"},
        headers=_auth(bob["token"]["access_token"]),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "read"

    # Verify read_at set in DB
    from app.modules.messaging.models import MessageReceipt

    result = await db_session.execute(
        select(MessageReceipt).where(
            MessageReceipt.message_id == message_id,
            MessageReceipt.user_id == bob["user"]["user_id"],
        )
    )
    receipt = result.scalar_one()
    assert receipt.read_at is not None


@pytest.mark.asyncio
async def test_n1_from_messaging_notifications_created(client: AsyncClient, db_session: AsyncSession) -> None:
    """N-1 (from messaging): sending a group message creates notifications for all members except sender."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    charlie = await _register(client, "charlie@example.com")

    group_id = await _create_group_with_member(client, alice["token"]["access_token"], bob["user"]["user_id"])
    # Add charlie too
    await client.post(
        f"/api/v1/groups/{group_id}/members",
        json={"user_id": charlie["user"]["user_id"]},
        headers=_auth(alice["token"]["access_token"]),
    )

    resp = await client.post(
        "/api/v1/messages",
        json={"scope_type": "group", "scope_id": group_id, "body": "Hi all"},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 201
    message_id = resp.json()["message_id"]

    # Notifications for bob and charlie (not alice the sender)
    result = await db_session.execute(
        select(Notification).where(Notification.message_id == message_id)
    )
    notifs = result.scalars().all()
    notified_users = {n.user_id for n in notifs}

    assert alice["user"]["user_id"] not in notified_users
    assert bob["user"]["user_id"] in notified_users
    assert charlie["user"]["user_id"] in notified_users
