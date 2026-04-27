from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class MessageCreate(BaseModel):
    scope_type: str  # group | channel | direct
    scope_id: str
    body: Optional[str] = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    message_id: str
    sender_id: str
    scope_type: str
    scope_id: str
    body: Optional[str]
    created_at: datetime


class ReceiptUpdate(BaseModel):
    status: str  # sent | delivered | read


class ReceiptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    receipt_id: str
    message_id: str
    user_id: str
    status: str
    sent_at: Optional[datetime]
    delivered_at: Optional[datetime]
    read_at: Optional[datetime]


class DirectConversationRequestCreate(BaseModel):
    recipient_id: str


class DirectConversationRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    request_id: str
    requester_id: str
    recipient_id: str
    status: str
    conversation_id: Optional[str]
    created_at: datetime
    resolved_at: Optional[datetime]


class DirectConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    conversation_id: str
    created_at: datetime
    updated_at: datetime
