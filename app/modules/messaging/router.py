from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.modules.auth.models import User
from app.modules.messaging import attachments as att_service
from app.modules.messaging import service
from app.modules.messaging.schemas import (
    AttachmentOut,
    DirectConversationOut,
    DirectConversationRequestCreate,
    DirectConversationRequestOut,
    MessageCreate,
    MessageOut,
    ReceiptOut,
    ReceiptUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["messaging"])


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

async def _enrich_message(db: AsyncSession, msg: object) -> MessageOut:
    atts = await service.get_attachments_for_message(db, msg.message_id)  # type: ignore[attr-defined]
    out = MessageOut.model_validate(msg)
    out.attachments = [AttachmentOut.model_validate(a) for a in atts]
    return out


@router.post("/messages", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
async def send_message(
    body: MessageCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MessageOut:
    msg = await service.send_message(
        db, current_user.user_id, body.scope_type, body.scope_id, body.body, body.attachment_ids or None
    )
    await db.commit()
    await db.refresh(msg)
    return await _enrich_message(db, msg)


@router.get("/messages", response_model=list[MessageOut])
async def list_messages(
    scope_type: str = Query(...),
    scope_id: str = Query(...),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[MessageOut]:
    messages = await service.list_messages(db, scope_type, scope_id, page, size)
    return [await _enrich_message(db, m) for m in messages]


@router.get("/messages/{message_id}", response_model=MessageOut)
async def get_message(
    message_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MessageOut:
    msg = await service.get_message(db, message_id)
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    return await _enrich_message(db, msg)


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

@router.post("/messages/{message_id}/receipts", response_model=ReceiptOut)
async def update_receipt(
    message_id: str,
    body: ReceiptUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReceiptOut:
    receipt = await service.update_receipt(db, message_id, current_user.user_id, body.status)
    await db.commit()
    await db.refresh(receipt)
    return ReceiptOut.model_validate(receipt)


# ---------------------------------------------------------------------------
# Direct conversations
# ---------------------------------------------------------------------------

@router.post(
    "/direct-conversations",
    response_model=DirectConversationRequestOut,
    status_code=status.HTTP_201_CREATED,
)
async def initiate_dm(
    body: DirectConversationRequestCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DirectConversationRequestOut:
    req, created = await service.initiate_dm(db, current_user.user_id, body.recipient_id)
    await db.commit()
    await db.refresh(req)
    # Return 200 if request already existed
    from fastapi.responses import JSONResponse

    out = DirectConversationRequestOut.model_validate(req)
    if not created:
        return JSONResponse(content=out.model_dump(mode="json"), status_code=200)  # type: ignore[return-value]
    return out


@router.post("/direct-conversations/{request_id}/accept", response_model=DirectConversationRequestOut)
async def accept_dm(
    request_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DirectConversationRequestOut:
    req = await service.accept_dm(db, request_id, current_user.user_id)
    await db.commit()
    await db.refresh(req)
    return DirectConversationRequestOut.model_validate(req)


@router.get("/direct-conversations/requests", response_model=list[DirectConversationRequestOut])
async def list_dm_requests(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DirectConversationRequestOut]:
    reqs = await service.list_dm_requests(db, current_user.user_id)
    return [DirectConversationRequestOut.model_validate(r) for r in reqs]


@router.get("/direct-conversations", response_model=list[dict])
async def list_direct_conversations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict]:
    return await service.list_direct_conversations(db, current_user.user_id)


# ---------------------------------------------------------------------------
# Attachments
# ---------------------------------------------------------------------------

@router.post("/attachments", response_model=AttachmentOut, status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    file: UploadFile,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AttachmentOut:
    attachment = await att_service.upload_attachment(
        db,
        file,
        current_user.user_id,
        settings.ATTACHMENT_STORAGE_PATH,
        settings.MAX_UPLOAD_BYTES,
    )
    await db.commit()
    await db.refresh(attachment)
    return AttachmentOut.model_validate(attachment)


@router.get("/attachments/{attachment_id}", response_model=AttachmentOut)
async def get_attachment(
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AttachmentOut:
    attachment = await att_service.get_attachment(db, attachment_id)
    if attachment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")
    return AttachmentOut.model_validate(attachment)


@router.get("/attachments/{attachment_id}/content")
async def download_attachment(
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FileResponse:
    attachment = await att_service.get_attachment(db, attachment_id)
    if attachment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")
    path = Path(attachment.storage_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found on disk")
    return FileResponse(
        path=str(path),
        media_type=attachment.content_type,
        filename=attachment.original_filename,
    )
