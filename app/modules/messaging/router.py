from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.modules.auth.models import User
from app.modules.messaging import service
from app.modules.messaging.schemas import (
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

@router.post("/messages", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
async def send_message(
    body: MessageCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MessageOut:
    msg = await service.send_message(db, current_user.user_id, body.scope_type, body.scope_id, body.body)
    await db.commit()
    await db.refresh(msg)
    return MessageOut.model_validate(msg)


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
    return [MessageOut.model_validate(m) for m in messages]


@router.get("/messages/{message_id}", response_model=MessageOut)
async def get_message(
    message_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MessageOut:
    msg = await service.get_message(db, message_id)
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    return MessageOut.model_validate(msg)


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


@router.get("/direct-conversations", response_model=list[DirectConversationOut])
async def list_direct_conversations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DirectConversationOut]:
    convs = await service.list_direct_conversations(db, current_user.user_id)
    return [DirectConversationOut.model_validate(c) for c in convs]
