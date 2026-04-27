"""Integration tests — I-1, I-2."""
import pytest
import pytest_asyncio
from collections.abc import AsyncGenerator
from pathlib import Path

from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.session import get_db
from app.main import app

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
async def client(db_session: AsyncSession, tmp_path: Path) -> AsyncGenerator[AsyncClient, None]:
    from unittest.mock import patch

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with patch("app.modules.messaging.router.settings") as mock_settings:
        mock_settings.ATTACHMENT_STORAGE_PATH = str(tmp_path)
        mock_settings.MAX_UPLOAD_BYTES = 50 * 1024 * 1024
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    app.dependency_overrides.clear()


async def _register(client: AsyncClient, email: str, password: str = "secret123") -> dict:  # type: ignore[type-arg]
    resp = await client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert resp.status_code == 201
    return resp.json()


def _auth(token: str) -> dict:  # type: ignore[type-arg]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_i1_full_group_flow(client: AsyncClient) -> None:
    """I-1: register → create group → add member → send message → check notification."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    alice_token = alice["token"]["access_token"]
    bob_id = bob["user"]["user_id"]

    # Create group
    group_resp = await client.post(
        "/api/v1/groups",
        json={"name": "TestGroup"},
        headers=_auth(alice_token),
    )
    assert group_resp.status_code == 201
    group_id = group_resp.json()["group_id"]

    # Add bob as member
    add_resp = await client.post(
        f"/api/v1/groups/{group_id}/members",
        json={"user_id": bob_id},
        headers=_auth(alice_token),
    )
    assert add_resp.status_code == 201

    # Alice sends message to group
    msg_resp = await client.post(
        "/api/v1/messages",
        json={"scope_type": "group", "scope_id": group_id, "body": "Hello group!"},
        headers=_auth(alice_token),
    )
    assert msg_resp.status_code == 201

    # Bob should have a notification
    bob_token = bob["token"]["access_token"]
    notif_resp = await client.get("/api/v1/notifications", headers=_auth(bob_token))
    assert notif_resp.status_code == 200
    notifications = notif_resp.json()
    assert len(notifications) >= 1


@pytest.mark.asyncio
async def test_i2_full_dm_flow(client: AsyncClient) -> None:
    """I-2: register 2 users → join same group → request DM → accept → send message."""
    alice = await _register(client, "alice2@example.com")
    bob = await _register(client, "bob2@example.com")
    alice_token = alice["token"]["access_token"]
    bob_token = bob["token"]["access_token"]
    bob_id = bob["user"]["user_id"]

    # Create group and add both users so they share a group
    group_resp = await client.post(
        "/api/v1/groups",
        json={"name": "SharedGroup"},
        headers=_auth(alice_token),
    )
    assert group_resp.status_code == 201
    group_id = group_resp.json()["group_id"]

    add_resp = await client.post(
        f"/api/v1/groups/{group_id}/members",
        json={"user_id": bob_id},
        headers=_auth(alice_token),
    )
    assert add_resp.status_code == 201

    # Alice requests DM with bob
    dm_resp = await client.post(
        "/api/v1/direct-conversations",
        json={"recipient_id": bob_id},
        headers=_auth(alice_token),
    )
    assert dm_resp.status_code in (200, 201)
    request_id = dm_resp.json()["request_id"]

    # Bob accepts
    accept_resp = await client.post(
        f"/api/v1/direct-conversations/{request_id}/accept",
        headers=_auth(bob_token),
    )
    assert accept_resp.status_code == 200
    assert accept_resp.json()["status"] == "accepted"
    conversation_id = accept_resp.json()["conversation_id"]

    # Alice sends DM
    msg_resp = await client.post(
        "/api/v1/messages",
        json={"scope_type": "direct", "scope_id": conversation_id, "body": "Hey Bob!"},
        headers=_auth(alice_token),
    )
    assert msg_resp.status_code == 201
