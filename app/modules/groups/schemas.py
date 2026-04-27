from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class GroupCreate(BaseModel):
    name: str
    description: Optional[str] = None


class GroupUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class GroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    group_id: str
    name: str
    description: Optional[str]
    created_at: datetime


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    group_id: str
    user_id: str
    role: str
    joined_at: datetime


class AddMemberRequest(BaseModel):
    user_id: str
    role: str = "member"


class ChannelCreate(BaseModel):
    name: str


class ChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    channel_id: str
    group_id: str
    name: str
    created_at: datetime


class ContactCreate(BaseModel):
    contact_user_id: str
    alias: Optional[str] = None


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    owner_id: str
    contact_user_id: str
    alias: Optional[str]
    created_at: datetime
