"""Chat REST routes (CHAT-005/008/009/013). Any active user; the room is shared."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.chat import ChatHistoryPage, ChatMessageOut
from app.services import chat_service

router = APIRouter(prefix="/chat", tags=["chat"])


@router.get("/messages", response_model=ChatHistoryPage)
def messages(
    cursor: str | None = Query(None, max_length=200),
    limit: int = Query(chat_service.DEFAULT_PAGE_SIZE, ge=1, le=chat_service.MAX_PAGE_SIZE),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows, next_cursor = chat_service.history(db, user, cursor, limit)
    items = [
        ChatMessageOut(
            id=m.id, sender_id=m.sender_id, sender_name=name, message=m.message, created_at=m.created_at
        )
        for m, name in rows
    ]
    return ChatHistoryPage(items=items, next_cursor=next_cursor)


@router.get("/unread-count", response_model=int)
def unread_count(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return chat_service.unread_count(db, user)


@router.post("/read", response_model=int)
def mark_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return chat_service.mark_read(db, user)
