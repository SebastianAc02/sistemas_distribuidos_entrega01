from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.messaging.models import (
    Attachment,
    DirectConversation,
    DirectConversationParticipant,
    DirectConversationRequest,
    Message,
    MessageAttachment,
    MessageReceipt,
)
from app.modules.groups import service as groups_service
from app.modules.groups.models import Channel
from app.modules.notifications import service as notif_service


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

async def _get_channel(db: AsyncSession, channel_id: str) -> Channel | None:
    result = await db.execute(select(Channel).where(Channel.channel_id == channel_id))
    return result.scalar_one_or_none()


async def _get_direct_participants(db: AsyncSession, conversation_id: str) -> list[DirectConversationParticipant]:
    result = await db.execute(
        select(DirectConversationParticipant).where(
            DirectConversationParticipant.conversation_id == conversation_id
        )
    )
    return list(result.scalars().all())


async def _create_receipts(db: AsyncSession, message_id: str, recipient_ids: list[str], sender_id: str) -> None:
    now = datetime.utcnow()
    for uid in recipient_ids:
        receipt = MessageReceipt(
            message_id=message_id,
            user_id=uid,
            status="sent",
            sent_at=now,
        )
        db.add(receipt)
    await db.flush()


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

async def send_message(
    db: AsyncSession,
    sender_id: str,
    scope_type: str,
    scope_id: str,
    body: str | None,
    attachment_ids: list[str] | None = None,
) -> Message:
    if body is None and not attachment_ids:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="body or attachment required")

    recipient_ids: list[str] = []

    if scope_type == "group":
        if not await groups_service.check_membership(db, scope_id, sender_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a group member")
        members = await groups_service.list_members(db, scope_id)
        recipient_ids = [m.user_id for m in members]

    elif scope_type == "channel":
        channel = await _get_channel(db, scope_id)
        if channel is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
        if not await groups_service.check_membership(db, channel.group_id, sender_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of the channel's group")
        members = await groups_service.list_members(db, channel.group_id)
        recipient_ids = [m.user_id for m in members]

    elif scope_type == "direct":
        participants = await _get_direct_participants(db, scope_id)
        participant_ids = [p.user_id for p in participants]
        if sender_id not in participant_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a conversation participant")
        recipient_ids = participant_ids

    else:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid scope_type")

    msg = Message(sender_id=sender_id, scope_type=scope_type, scope_id=scope_id, body=body)
    db.add(msg)
    await db.flush()

    await _create_receipts(db, msg.message_id, recipient_ids, sender_id)
    await notif_service.create_notifications_for_message(
        db, msg.message_id, scope_type, scope_id, sender_id, recipient_ids
    )

    if attachment_ids:
        from app.modules.messaging.attachments import link_to_message

        for att_id in attachment_ids:
            await link_to_message(db, msg.message_id, att_id)

    return msg


async def list_messages(
    db: AsyncSession,
    scope_type: str,
    scope_id: str,
    page: int,
    size: int,
) -> list[Message]:
    offset = (page - 1) * size
    result = await db.execute(
        select(Message)
        .where(Message.scope_type == scope_type, Message.scope_id == scope_id)
        .order_by(Message.created_at.desc())
        .offset(offset)
        .limit(size)
    )
    return list(result.scalars().all())


async def get_message(db: AsyncSession, message_id: str) -> Message | None:
    result = await db.execute(select(Message).where(Message.message_id == message_id))
    return result.scalar_one_or_none()


async def get_attachments_for_message(db: AsyncSession, message_id: str) -> list[Attachment]:
    result = await db.execute(
        select(Attachment)
        .join(MessageAttachment, Attachment.attachment_id == MessageAttachment.attachment_id)
        .where(MessageAttachment.message_id == message_id)
    )
    return list(result.scalars().all())


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

async def update_receipt(
    db: AsyncSession,
    message_id: str,
    user_id: str,
    new_status: str,
) -> MessageReceipt:
    result = await db.execute(
        select(MessageReceipt).where(
            MessageReceipt.message_id == message_id,
            MessageReceipt.user_id == user_id,
        )
    )
    receipt = result.scalar_one_or_none()
    now = datetime.utcnow()

    if receipt is None:
        receipt = MessageReceipt(message_id=message_id, user_id=user_id, status=new_status)
        db.add(receipt)

    receipt.status = new_status
    if new_status == "sent" and receipt.sent_at is None:
        receipt.sent_at = now
    elif new_status == "delivered" and receipt.delivered_at is None:
        receipt.delivered_at = now
    elif new_status == "read" and receipt.read_at is None:
        receipt.read_at = now

    await db.flush()
    return receipt


# ---------------------------------------------------------------------------
# Direct conversations
# ---------------------------------------------------------------------------

async def _find_existing_request(
    db: AsyncSession,
    requester_id: str,
    recipient_id: str,
) -> DirectConversationRequest | None:
    result = await db.execute(
        select(DirectConversationRequest).where(
            (
                (DirectConversationRequest.requester_id == requester_id)
                & (DirectConversationRequest.recipient_id == recipient_id)
            )
            | (
                (DirectConversationRequest.requester_id == recipient_id)
                & (DirectConversationRequest.recipient_id == requester_id)
            )
        )
    )
    return result.scalars().first()


async def initiate_dm(
    db: AsyncSession,
    requester_id: str,
    recipient_id: str,
) -> tuple[DirectConversationRequest, bool]:
    """Return (request, created). created=False if request already existed."""
    if not await groups_service.check_shared_group(db, requester_id, recipient_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No shared group with this user")

    existing = await _find_existing_request(db, requester_id, recipient_id)
    if existing:
        return existing, False

    req = DirectConversationRequest(requester_id=requester_id, recipient_id=recipient_id)
    db.add(req)
    await db.flush()
    return req, True


async def accept_dm(
    db: AsyncSession,
    request_id: str,
    user_id: str,
) -> DirectConversationRequest:
    result = await db.execute(
        select(DirectConversationRequest).where(DirectConversationRequest.request_id == request_id)
    )
    req = result.scalar_one_or_none()
    if req is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found")
    if req.recipient_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the recipient can accept")
    if req.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Request already resolved")

    conv = DirectConversation()
    db.add(conv)
    await db.flush()

    for uid in (req.requester_id, req.recipient_id):
        db.add(DirectConversationParticipant(conversation_id=conv.conversation_id, user_id=uid))

    req.status = "accepted"
    req.conversation_id = conv.conversation_id
    req.resolved_at = datetime.utcnow()
    await db.flush()
    return req


async def list_direct_conversations(
    db: AsyncSession,
    user_id: str,
) -> list[dict]:
    result = await db.execute(
        select(DirectConversation, DirectConversationParticipant)
        .join(
            DirectConversationParticipant,
            DirectConversation.conversation_id == DirectConversationParticipant.conversation_id,
        )
        .where(DirectConversationParticipant.user_id == user_id)
    )
    rows = result.all()
    # For each conversation find the other participant
    enriched = []
    for conv, _ in rows:
        peer_result = await db.execute(
            select(DirectConversationParticipant).where(
                DirectConversationParticipant.conversation_id == conv.conversation_id,
                DirectConversationParticipant.user_id != user_id,
            )
        )
        peer = peer_result.scalar_one_or_none()
        enriched.append({
            "conversation_id": conv.conversation_id,
            "peer_user_id": peer.user_id if peer else None,
            "created_at": conv.created_at,
            "updated_at": conv.updated_at,
        })
    return enriched


async def list_dm_requests(
    db: AsyncSession,
    user_id: str,
) -> list[DirectConversationRequest]:
    result = await db.execute(
        select(DirectConversationRequest).where(
            (DirectConversationRequest.requester_id == user_id)
            | (DirectConversationRequest.recipient_id == user_id)
        )
    )
    return list(result.scalars().all())
