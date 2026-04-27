import hashlib
from pathlib import Path
from datetime import datetime
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.messaging.models import Attachment, MessageAttachment


async def upload_attachment(
    db: AsyncSession,
    file: UploadFile,
    creator_id: str,
    storage_base: str,
    max_bytes: int,
) -> Attachment:
    content = await file.read()
    if len(content) > max_bytes:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="File too large")

    sha256 = hashlib.sha256(content).hexdigest()
    now = datetime.utcnow()
    stored_filename = f"{uuid4().hex}_{file.filename}"
    rel_path = Path(str(now.year)) / str(now.month).zfill(2) / stored_filename
    full_path = Path(storage_base) / rel_path
    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_bytes(content)

    attachment = Attachment(
        original_filename=file.filename or "upload",
        stored_filename=stored_filename,
        content_type=file.content_type or "application/octet-stream",
        size_bytes=len(content),
        sha256=sha256,
        storage_path=str(full_path),
        creator_id=creator_id,
    )
    db.add(attachment)
    await db.flush()
    return attachment


async def get_attachment(db: AsyncSession, attachment_id: str) -> Attachment | None:
    result = await db.execute(select(Attachment).where(Attachment.attachment_id == attachment_id))
    return result.scalar_one_or_none()


async def link_to_message(db: AsyncSession, message_id: str, attachment_id: str) -> None:
    db.add(MessageAttachment(message_id=message_id, attachment_id=attachment_id))
    await db.flush()
