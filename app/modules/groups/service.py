from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from app.modules.groups.models import Channel, Contact, Group, GroupMember


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------

async def create_group(db: AsyncSession, name: str, description: str | None, creator_id: str) -> Group:
    group = Group(name=name, description=description)
    db.add(group)
    await db.flush()
    member = GroupMember(group_id=group.group_id, user_id=creator_id, role="admin")
    db.add(member)
    await db.flush()
    return group


async def list_groups(db: AsyncSession, user_id: str) -> list[Group]:
    result = await db.execute(
        select(Group)
        .join(GroupMember, Group.group_id == GroupMember.group_id)
        .where(GroupMember.user_id == user_id)
    )
    return list(result.scalars().all())


async def get_group(db: AsyncSession, group_id: str) -> Group | None:
    result = await db.execute(select(Group).where(Group.group_id == group_id))
    return result.scalar_one_or_none()


async def update_group(db: AsyncSession, group_id: str, name: str | None, description: str | None) -> Group:
    group = await get_group(db, group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    if name is not None:
        group.name = name
    if description is not None:
        group.description = description
    await db.flush()
    return group


async def delete_group(db: AsyncSession, group_id: str) -> None:
    group = await get_group(db, group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    await db.delete(group)
    await db.flush()


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------

async def get_member(db: AsyncSession, group_id: str, user_id: str) -> GroupMember | None:
    result = await db.execute(
        select(GroupMember).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def check_membership(db: AsyncSession, group_id: str, user_id: str) -> bool:
    return await get_member(db, group_id, user_id) is not None


async def list_members(db: AsyncSession, group_id: str) -> list[GroupMember]:
    result = await db.execute(
        select(GroupMember).where(GroupMember.group_id == group_id)
    )
    return list(result.scalars().all())


async def add_member(db: AsyncSession, group_id: str, user_id: str, role: str = "member") -> GroupMember:
    existing = await get_member(db, group_id, user_id)
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User already a member")
    member = GroupMember(group_id=group_id, user_id=user_id, role=role)
    db.add(member)
    await db.flush()
    return member


async def remove_member(db: AsyncSession, group_id: str, user_id: str) -> None:
    member = await get_member(db, group_id, user_id)
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    await db.delete(member)
    await db.flush()


# ---------------------------------------------------------------------------
# Shared group check (for DM authorization)
# ---------------------------------------------------------------------------

async def check_shared_group(db: AsyncSession, user_id_1: str, user_id_2: str) -> bool:
    result_1 = await db.execute(
        select(GroupMember.group_id).where(GroupMember.user_id == user_id_1)
    )
    groups_1 = {row[0] for row in result_1}
    if not groups_1:
        return False
    result_2 = await db.execute(
        select(GroupMember.group_id).where(GroupMember.user_id == user_id_2)
    )
    groups_2 = {row[0] for row in result_2}
    return bool(groups_1 & groups_2)


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------

async def list_channels(db: AsyncSession, group_id: str) -> list[Channel]:
    result = await db.execute(select(Channel).where(Channel.group_id == group_id))
    return list(result.scalars().all())


async def create_channel(db: AsyncSession, group_id: str, name: str) -> Channel:
    channel = Channel(group_id=group_id, name=name)
    db.add(channel)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Channel name already exists in this group")
    return channel


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------

async def add_contact(db: AsyncSession, owner_id: str, contact_user_id: str, alias: str | None) -> Contact:
    contact = Contact(owner_id=owner_id, contact_user_id=contact_user_id, alias=alias)
    db.add(contact)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Contact already exists")
    return contact


async def list_contacts(db: AsyncSession, owner_id: str) -> list[Contact]:
    result = await db.execute(select(Contact).where(Contact.owner_id == owner_id))
    return list(result.scalars().all())
