from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.modules.auth.models import User


async def register(
    db: AsyncSession,
    email: str,
    password: str,
    display_name: str | None = None,
) -> User:
    existing = await get_user_by_email(db, email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    if display_name is None or display_name.strip() == "":
        display_name = email.split("@")[0]

    now = datetime.now(tz=timezone.utc).replace(tzinfo=None)
    user = User(
        user_id=uuid4().hex,
        email=email,
        display_name=display_name,
        password_hash=hash_password(password),
        is_active=True,
        is_online=False,
        created_at=now,
        updated_at=now,
        last_login_at=None,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def login(
    db: AsyncSession,
    identifier: str,
    password: str,
) -> User:
    # Try lookup by email first, then by user_id
    user: User | None = await get_user_by_email(db, identifier)
    if user is None:
        user = await get_user(db, identifier)

    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user.last_login_at = datetime.now(tz=timezone.utc).replace(tzinfo=None)
    user.updated_at = datetime.now(tz=timezone.utc).replace(tzinfo=None)
    await db.commit()
    await db.refresh(user)
    return user


async def get_user(db: AsyncSession, user_id: str) -> User | None:
    result = await db.execute(select(User).where(User.user_id == user_id))
    return result.scalar_one_or_none()


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def update_presence(db: AsyncSession, user_id: str, is_online: bool) -> User:
    user = await get_user(db, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    user.is_online = is_online
    user.updated_at = datetime.now(tz=timezone.utc).replace(tzinfo=None)
    await db.commit()
    await db.refresh(user)
    return user
