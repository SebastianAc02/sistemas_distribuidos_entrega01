"""Groups module tests — G-1 through G-8."""
import pytest
import pytest_asyncio
from collections.abc import AsyncGenerator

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


def _auth(token: str) -> dict:  # type: ignore[type-arg]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_g1_create_group(client: AsyncClient, db_session: AsyncSession) -> None:
    """G-1: Create group → 201, creator is admin in group_members."""
    data = await _register(client)
    token = data["token"]["access_token"]
    user_id = data["user"]["user_id"]

    resp = await client.post("/api/v1/groups", json={"name": "Devs"}, headers=_auth(token))
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Devs"
    group_id = body["group_id"]

    # Verify admin membership in DB
    from sqlalchemy import select
    from app.modules.groups.models import GroupMember

    result = await db_session.execute(
        select(GroupMember).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id == user_id,
        )
    )
    member = result.scalar_one()
    assert member.role == "admin"


@pytest.mark.asyncio
async def test_g2_list_groups_only_mine(client: AsyncClient) -> None:
    """G-2: List groups (only mine) → groups for other users not visible."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")

    # Alice creates a group
    resp = await client.post(
        "/api/v1/groups", json={"name": "Alice's Group"}, headers=_auth(alice["token"]["access_token"])
    )
    assert resp.status_code == 201

    # Bob lists groups — should be empty
    resp = await client.get("/api/v1/groups", headers=_auth(bob["token"]["access_token"]))
    assert resp.status_code == 200
    assert resp.json() == []

    # Alice lists groups — should see hers
    resp = await client.get("/api/v1/groups", headers=_auth(alice["token"]["access_token"]))
    assert resp.status_code == 200
    assert len(resp.json()) == 1
    assert resp.json()[0]["name"] == "Alice's Group"


@pytest.mark.asyncio
async def test_g3_add_member_as_admin(client: AsyncClient) -> None:
    """G-3: Add member (as admin) → 201."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")

    group_resp = await client.post(
        "/api/v1/groups", json={"name": "Team"}, headers=_auth(alice["token"]["access_token"])
    )
    group_id = group_resp.json()["group_id"]

    resp = await client.post(
        f"/api/v1/groups/{group_id}/members",
        json={"user_id": bob["user"]["user_id"]},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 201
    assert resp.json()["user_id"] == bob["user"]["user_id"]
    assert resp.json()["role"] == "member"


@pytest.mark.asyncio
async def test_g4_add_member_as_non_admin(client: AsyncClient) -> None:
    """G-4: Add member (as non-admin) → 403."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    charlie = await _register(client, "charlie@example.com")

    group_resp = await client.post(
        "/api/v1/groups", json={"name": "Team"}, headers=_auth(alice["token"]["access_token"])
    )
    group_id = group_resp.json()["group_id"]

    # Add bob as regular member
    await client.post(
        f"/api/v1/groups/{group_id}/members",
        json={"user_id": bob["user"]["user_id"]},
        headers=_auth(alice["token"]["access_token"]),
    )

    # Bob tries to add charlie — should fail
    resp = await client.post(
        f"/api/v1/groups/{group_id}/members",
        json={"user_id": charlie["user"]["user_id"]},
        headers=_auth(bob["token"]["access_token"]),
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_g5_remove_member_as_admin(client: AsyncClient) -> None:
    """G-5: Remove member (as admin) → 204."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")

    group_resp = await client.post(
        "/api/v1/groups", json={"name": "Team"}, headers=_auth(alice["token"]["access_token"])
    )
    group_id = group_resp.json()["group_id"]

    await client.post(
        f"/api/v1/groups/{group_id}/members",
        json={"user_id": bob["user"]["user_id"]},
        headers=_auth(alice["token"]["access_token"]),
    )

    resp = await client.delete(
        f"/api/v1/groups/{group_id}/members/{bob['user']['user_id']}",
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_g6_create_channel(client: AsyncClient) -> None:
    """G-6: Create channel in group → 201."""
    alice = await _register(client, "alice@example.com")
    group_resp = await client.post(
        "/api/v1/groups", json={"name": "Team"}, headers=_auth(alice["token"]["access_token"])
    )
    group_id = group_resp.json()["group_id"]

    resp = await client.post(
        f"/api/v1/groups/{group_id}/channels",
        json={"name": "general"},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 201
    assert resp.json()["name"] == "general"
    assert resp.json()["group_id"] == group_id


@pytest.mark.asyncio
async def test_g7_duplicate_channel_name(client: AsyncClient) -> None:
    """G-7: Duplicate channel name in same group → 409."""
    alice = await _register(client, "alice@example.com")
    group_resp = await client.post(
        "/api/v1/groups", json={"name": "Team"}, headers=_auth(alice["token"]["access_token"])
    )
    group_id = group_resp.json()["group_id"]

    await client.post(
        f"/api/v1/groups/{group_id}/channels",
        json={"name": "general"},
        headers=_auth(alice["token"]["access_token"]),
    )
    resp = await client.post(
        f"/api/v1/groups/{group_id}/channels",
        json={"name": "general"},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_g8_add_contact(client: AsyncClient) -> None:
    """G-8: Add contact → 201."""
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")

    resp = await client.post(
        "/api/v1/contacts",
        json={"contact_user_id": bob["user"]["user_id"], "alias": "Bobby"},
        headers=_auth(alice["token"]["access_token"]),
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["contact_user_id"] == bob["user"]["user_id"]
    assert body["alias"] == "Bobby"
