from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.modules.auth.models import User
from app.modules.groups import service
from app.modules.groups.schemas import (
    AddMemberRequest,
    ChannelCreate,
    ChannelOut,
    ContactCreate,
    ContactOut,
    GroupCreate,
    GroupOut,
    GroupUpdate,
    MemberOut,
)

router = APIRouter(prefix="/api/v1", tags=["groups"])


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------

@router.post("/groups", response_model=GroupOut, status_code=status.HTTP_201_CREATED)
async def create_group(
    body: GroupCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GroupOut:
    group = await service.create_group(db, body.name, body.description, current_user.user_id)
    await db.commit()
    await db.refresh(group)
    return GroupOut.model_validate(group)


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[GroupOut]:
    groups = await service.list_groups(db, current_user.user_id)
    return [GroupOut.model_validate(g) for g in groups]


@router.get("/groups/{group_id}", response_model=GroupOut)
async def get_group(
    group_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GroupOut:
    group = await service.get_group(db, group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    return GroupOut.model_validate(group)


@router.patch("/groups/{group_id}", response_model=GroupOut)
async def update_group(
    group_id: str,
    body: GroupUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GroupOut:
    member = await service.get_member(db, group_id, current_user.user_id)
    if member is None or member.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    group = await service.update_group(db, group_id, body.name, body.description)
    await db.commit()
    await db.refresh(group)
    return GroupOut.model_validate(group)


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
    group_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    member = await service.get_member(db, group_id, current_user.user_id)
    if member is None or member.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    await service.delete_group(db, group_id)
    await db.commit()


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------

@router.get("/groups/{group_id}/members", response_model=list[MemberOut])
async def list_members(
    group_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[MemberOut]:
    if not await service.check_membership(db, group_id, current_user.user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member")
    members = await service.list_members(db, group_id)
    return [MemberOut.model_validate(m) for m in members]


@router.post("/groups/{group_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(
    group_id: str,
    body: AddMemberRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MemberOut:
    member = await service.get_member(db, group_id, current_user.user_id)
    if member is None or member.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    new_member = await service.add_member(db, group_id, body.user_id, body.role)
    await db.commit()
    await db.refresh(new_member)
    return MemberOut.model_validate(new_member)


@router.delete("/groups/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    group_id: str,
    user_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    member = await service.get_member(db, group_id, current_user.user_id)
    if member is None or member.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    await service.remove_member(db, group_id, user_id)
    await db.commit()


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------

@router.get("/groups/{group_id}/channels", response_model=list[ChannelOut])
async def list_channels(
    group_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ChannelOut]:
    if not await service.check_membership(db, group_id, current_user.user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member")
    channels = await service.list_channels(db, group_id)
    return [ChannelOut.model_validate(c) for c in channels]


@router.post("/groups/{group_id}/channels", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
async def create_channel(
    group_id: str,
    body: ChannelCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ChannelOut:
    member = await service.get_member(db, group_id, current_user.user_id)
    if member is None or member.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    channel = await service.create_channel(db, group_id, body.name)
    await db.commit()
    await db.refresh(channel)
    return ChannelOut.model_validate(channel)


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------

@router.post("/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
async def add_contact(
    body: ContactCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ContactOut:
    contact = await service.add_contact(db, current_user.user_id, body.contact_user_id, body.alias)
    await db.commit()
    await db.refresh(contact)
    return ContactOut.model_validate(contact)


@router.get("/contacts", response_model=list[ContactOut])
async def list_contacts(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ContactOut]:
    contacts = await service.list_contacts(db, current_user.user_id)
    return [ContactOut.model_validate(c) for c in contacts]
