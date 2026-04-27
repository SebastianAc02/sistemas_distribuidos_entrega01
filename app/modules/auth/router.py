from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.security import create_access_token
from app.db.session import get_db
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    AuthResponse,
    LoginRequest,
    PresenceRequest,
    RegisterRequest,
    TokenOut,
    UserOut,
)
from app.modules.auth import service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    user = await service.register(db, email=body.email, password=body.password)
    token = create_access_token(user.user_id)
    return AuthResponse(
        user=UserOut.model_validate(user),
        token=TokenOut(access_token=token),
    )


@router.post("/login", response_model=AuthResponse, status_code=status.HTTP_200_OK)
async def login(
    body: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    user = await service.login(db, identifier=body.identifier, password=body.password)
    token = create_access_token(user.user_id)
    return AuthResponse(
        user=UserOut.model_validate(user),
        token=TokenOut(access_token=token),
    )


@router.get("/me", response_model=UserOut)
async def me(
    current_user: User = Depends(get_current_user),
) -> UserOut:
    return UserOut.model_validate(current_user)


@router.get("/users/{user_id}", response_model=UserOut)
async def get_user(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UserOut:
    from fastapi import HTTPException

    user = await service.get_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return UserOut.model_validate(user)


@router.post("/presence", response_model=UserOut)
async def presence(
    body: PresenceRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UserOut:
    user = await service.update_presence(db, current_user.user_id, body.is_online)
    return UserOut.model_validate(user)
