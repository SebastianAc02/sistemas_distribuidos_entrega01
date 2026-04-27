"""Auth module integration tests — A-1 through A-7."""
import pytest
import pytest_asyncio
from collections.abc import AsyncGenerator

from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.session import get_db
from app.main import app

# ---------------------------------------------------------------------------
# In-memory SQLite fixtures (isolated per test)
# ---------------------------------------------------------------------------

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
# Helper
# ---------------------------------------------------------------------------

async def _register(client: AsyncClient, email: str = "alice@example.com", password: str = "secret123") -> dict:  # type: ignore[type-arg]
    resp = await client.post("/api/v1/auth/register", json={"email": email, "password": password})
    return resp.json()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a1_register_new_user(client: AsyncClient) -> None:
    """A-1: Register new user → 201, returns user_id + JWT."""
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice@example.com", "password": "secret123"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "user" in body
    assert "token" in body
    assert body["user"]["user_id"]
    assert len(body["user"]["user_id"]) == 32  # UUID without dashes
    assert body["token"]["access_token"]
    assert body["token"]["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_a2_login_correct_password(client: AsyncClient) -> None:
    """A-2: Login with correct password → 200, returns JWT."""
    await _register(client)
    resp = await client.post(
        "/api/v1/auth/login",
        json={"identifier": "alice@example.com", "password": "secret123"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["token"]["access_token"]


@pytest.mark.asyncio
async def test_a3_login_wrong_password(client: AsyncClient) -> None:
    """A-3: Login with wrong password → 401."""
    await _register(client)
    resp = await client.post(
        "/api/v1/auth/login",
        json={"identifier": "alice@example.com", "password": "wrongpassword"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_a4_protected_route_valid_jwt(client: AsyncClient) -> None:
    """A-4: Access protected route with valid JWT → 200."""
    data = await _register(client)
    token = data["token"]["access_token"]
    resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["email"] == "alice@example.com"


@pytest.mark.asyncio
async def test_a5_protected_route_expired_jwt(client: AsyncClient) -> None:
    """A-5: Access protected route with expired/invalid JWT → 401."""
    resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer this.is.not.a.valid.token"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_a6_register_duplicate_email(client: AsyncClient) -> None:
    """A-6: Register duplicate email → 409."""
    await _register(client)
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice@example.com", "password": "another123"},
    )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_a7_update_presence(client: AsyncClient, db_session: AsyncSession) -> None:
    """A-7: Update presence (online/offline) → 200, is_online updated in DB."""
    data = await _register(client)
    token = data["token"]["access_token"]
    user_id = data["user"]["user_id"]

    # Set online
    resp = await client.post(
        "/api/v1/auth/presence",
        json={"is_online": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["is_online"] is True

    # Verify in DB
    from sqlalchemy import select
    from app.modules.auth.models import User

    result = await db_session.execute(select(User).where(User.user_id == user_id))
    user = result.scalar_one()
    assert user.is_online is True

    # Set offline
    resp2 = await client.post(
        "/api/v1/auth/presence",
        json={"is_online": False},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["is_online"] is False
