"""Chat REST routes (CHAT-005/008/009/013). Any active user; the room is shared."""

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core import security
from app.core.cookies import ACCESS_COOKIE
from app.db.session import get_db
from app.models.user import User
from app.schemas.chat import (
    ChatHistoryPage,
    ChatMessageOut,
    ReactionIn,
    ReactionOut,
    WsTicketOut,
)
from app.services import auth_service, chat_service
from app.ws.manager import connection_manager
from app.ws.tickets import TICKET_TTL_SECONDS, SocketSession, ticket_store

router = APIRouter(prefix="/chat", tags=["chat"])


def _reactions(rows) -> list[ReactionOut]:
    return [ReactionOut(user_id=r.user_id, user_name=name, emoji=r.emoji) for r, name in rows]


@router.post("/ws-ticket", response_model=WsTicketOut)
def ws_ticket(request: Request, user: User = Depends(get_current_user)):
    """A single-use ticket for one chat socket. `get_current_user` has validated the cookie;
    it is decoded again only for the expiry the socket must not outlive."""
    try:
        claims = security.decode_token(request.cookies[ACCESS_COOKIE], "access")
    except security.TokenError:  # expired since the check a moment ago
        raise auth_service.unauthorized() from None
    ticket = ticket_store.issue(SocketSession(user.id, claims.version, claims.expires_at))
    return WsTicketOut(ticket=ticket, expires_in=TICKET_TTL_SECONDS)


@router.get("/messages", response_model=ChatHistoryPage)
def messages(
    cursor: str | None = Query(None, max_length=200),
    limit: int = Query(chat_service.DEFAULT_PAGE_SIZE, ge=1, le=chat_service.MAX_PAGE_SIZE),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows, next_cursor = chat_service.history(db, user, cursor, limit)
    reactions = chat_service.reactions_for(db, [m.id for m, _ in rows])
    items = [
        ChatMessageOut(
            id=m.id, sender_id=m.sender_id, sender_name=name, message=m.message, created_at=m.created_at,
            reactions=_reactions(reactions.get(m.id, [])),
        )
        for m, name in rows
    ]
    return ChatHistoryPage(items=items, next_cursor=next_cursor)


@router.post("/messages/{message_id}/reaction", response_model=list[ReactionOut])
def react(
    message_id: uuid.UUID,
    body: ReactionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns the message's reactions and sends them to every open chat."""
    chat_service.set_reaction(db, user, message_id, body.emoji)
    reactions = _reactions(chat_service.reactions_for(db, [message_id]).get(message_id, []))
    connection_manager.broadcast(
        {
            "type": "reaction",
            "message_id": str(message_id),
            "reactions": [r.model_dump(mode="json") for r in reactions],
        }
    )
    return reactions


@router.get("/unread-count", response_model=int)
def unread_count(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return chat_service.unread_count(db, user)


@router.post("/read", response_model=int)
def mark_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return chat_service.mark_read(db, user)
