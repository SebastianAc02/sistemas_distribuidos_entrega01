from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import Notification


async def create_notifications_for_message(
    db: AsyncSession,
    message_id: str,
    scope_type: str,
    scope_id: str,
    sender_id: str,
    recipient_ids: list[str],
) -> list[Notification]:
    """Create one notification per recipient, excluding the sender."""
    notifications = [
        Notification(
            user_id=uid,
            message_id=message_id,
            scope_type=scope_type,
            scope_id=scope_id,
        )
        for uid in recipient_ids
        if uid != sender_id
    ]
    db.add_all(notifications)
    await db.flush()
    return notifications


async def list_notifications(
    db: AsyncSession,
    user_id: str,
) -> tuple[list[Notification], int]:
    result = await db.execute(
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc())
    )
    notifications = list(result.scalars().all())
    unread_count = sum(1 for n in notifications if not n.is_read)
    return notifications, unread_count


async def mark_as_read(
    db: AsyncSession,
    notification_id: str,
    user_id: str,
) -> Notification:
    result = await db.execute(
        select(Notification).where(Notification.notification_id == notification_id)
    )
    notif = result.scalar_one_or_none()
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    if notif.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your notification")
    notif.is_read = True
    await db.flush()
    return notif
