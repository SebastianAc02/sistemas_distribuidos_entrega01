"""Attachment tests — M-8, M-9, M-10, I-3."""
import hashlib
import pytest
import pytest_asyncio
from collections.abc import AsyncGenerator
from pathlib import Path
from unittest.mock import patch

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
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    # Override storage path to tmp_path so tests don't write to ./data/
    with patch("app.modules.messaging.router.settings") as mock_settings:
        mock_settings.ATTACHMENT_STORAGE_PATH = str(tmp_path)
        mock_settings.MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def small_limit_client(db_session: AsyncSession, tmp_path: Path) -> AsyncGenerator[AsyncClient, None]:
    """Client with 10-byte upload limit for M-9."""
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with patch("app.modules.messaging.router.settings") as mock_settings:
        mock_settings.ATTACHMENT_STORAGE_PATH = str(tmp_path)
        mock_settings.MAX_UPLOAD_BYTES = 10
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
async def test_m8_upload_file(client: AsyncClient) -> None:
    """M-8: Upload file (< 50 MB) → 201, returns attachment_id."""
    data = await _register(client)
    token = data["token"]["access_token"]

    file_content = b"Hello, this is a test file!"
    resp = await client.post(
        "/api/v1/attachments",
        files={"file": ("test.txt", file_content, "text/plain")},
        headers=_auth(token),
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "attachment_id" in body
    assert body["original_filename"] == "test.txt"
    assert body["content_type"] == "text/plain"
    assert body["size_bytes"] == len(file_content)
    expected_sha256 = hashlib.sha256(file_content).hexdigest()
    assert body["sha256"] == expected_sha256


@pytest.mark.asyncio
async def test_m9_upload_file_too_large(small_limit_client: AsyncClient) -> None:
    """M-9: Upload file (> limit) → 413."""
    data = await _register(small_limit_client)
    token = data["token"]["access_token"]

    file_content = b"This content exceeds 10 bytes"
    resp = await small_limit_client.post(
        "/api/v1/attachments",
        files={"file": ("big.txt", file_content, "text/plain")},
        headers=_auth(token),
    )
    assert resp.status_code == 413


@pytest.mark.asyncio
async def test_m10_download_file(client: AsyncClient) -> None:
    """M-10: Download file → 200, correct content-type, matching sha256."""
    data = await _register(client)
    token = data["token"]["access_token"]

    file_content = b"Download me!"
    upload_resp = await client.post(
        "/api/v1/attachments",
        files={"file": ("download.txt", file_content, "text/plain")},
        headers=_auth(token),
    )
    assert upload_resp.status_code == 201
    attachment_id = upload_resp.json()["attachment_id"]

    resp = await client.get(f"/api/v1/attachments/{attachment_id}/content", headers=_auth(token))
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    downloaded = resp.content
    assert downloaded == file_content
    assert hashlib.sha256(downloaded).hexdigest() == upload_resp.json()["sha256"]


@pytest.mark.asyncio
async def test_i3_file_sharing_flow(client: AsyncClient) -> None:
    """I-3: Upload → send message with attachment → download. File content matches."""
    alice = await _register(client, "alice@example.com")
    token = alice["token"]["access_token"]

    # Create a group (solo, just alice)
    group_resp = await client.post("/api/v1/groups", json={"name": "Solo"}, headers=_auth(token))
    group_id = group_resp.json()["group_id"]

    # Upload file
    file_content = b"Shared file content"
    upload_resp = await client.post(
        "/api/v1/attachments",
        files={"file": ("shared.txt", file_content, "text/plain")},
        headers=_auth(token),
    )
    assert upload_resp.status_code == 201
    attachment_id = upload_resp.json()["attachment_id"]

    # Send message with attachment
    msg_resp = await client.post(
        "/api/v1/messages",
        json={
            "scope_type": "group",
            "scope_id": group_id,
            "body": "Check this file",
            "attachment_ids": [attachment_id],
        },
        headers=_auth(token),
    )
    assert msg_resp.status_code == 201

    # Download and verify content matches
    dl_resp = await client.get(f"/api/v1/attachments/{attachment_id}/content", headers=_auth(token))
    assert dl_resp.status_code == 200
    assert dl_resp.content == file_content
