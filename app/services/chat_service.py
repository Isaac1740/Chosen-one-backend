"""The single shared chat room (CHAT-001..013). Every active user sees every message."""

import base64
import uuid
from datetime import datetime

from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.deps import not_found
from app.core.errors import validation_error
from app.models.chat_message import MESSAGE_MAX_LENGTH, ChatMessage
from app.models.chat_reaction import REACTION_EMOJIS, ChatReaction
from app.models.user import User
from app.services import auth_service

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50


def _clean_text(text: str) -> str:
    text = text.strip()
    if not text:
        raise validation_error("text", "Message must not be blank.")
    if len(text) > MESSAGE_MAX_LENGTH:
        raise validation_error("text", f"Message must be at most {MESSAGE_MAX_LENGTH} characters.")
    # PostgreSQL cannot store NUL, and an unpaired surrogate cannot be encoded as UTF-8.
    if any(ch == "\x00" or "\ud800" <= ch <= "\udfff" for ch in text):
        raise validation_error("text", "Message contains unsupported characters.")
    return text


def post_message(db: Session, user: User, text: str) -> ChatMessage:
    """Validate and persist (CHAT-011). The caller broadcasts only after this returns (OQ-59)."""
    if not user.is_active:
        raise auth_service.unauthorized()
    message = ChatMessage(sender_id=user.id, message=_clean_text(text))
    db.add(message)
    db.commit()
    db.refresh(message)  # server-side created_at
    return message


def _encode_cursor(message: ChatMessage) -> str:
    raw = f"{message.created_at.isoformat()}|{message.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        created_at, message_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        when = datetime.fromisoformat(created_at)
        if when.tzinfo is None:
            raise ValueError("naive timestamp")
        return when, uuid.UUID(message_id)
    except ValueError:
        raise validation_error("cursor", "Invalid cursor.") from None


def history(
    db: Session, user: User, cursor: str | None = None, limit: int = DEFAULT_PAGE_SIZE
) -> tuple[list[tuple[ChatMessage, str]], str | None]:
    """Newest first by (created_at, id) (OQ-55). Returns (message, sender name) rows and the
    cursor for the next (older) page, or None. Deactivated senders are included (OQ-62)."""
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    stmt = (
        select(ChatMessage, User.name)
        .join(User, User.id == ChatMessage.sender_id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(limit + 1)  # one extra row tells whether an older page exists
    )
    if cursor:
        stmt = stmt.where(tuple_(ChatMessage.created_at, ChatMessage.id) < _decode_cursor(cursor))
    rows = [(message, name) for message, name in db.execute(stmt)]
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, _encode_cursor(rows[-1][0]) if more else None


def reactions_for(
    db: Session, message_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[ChatReaction, str]]]:
    """(reaction, user name) rows per message, oldest first."""
    found: dict[uuid.UUID, list[tuple[ChatReaction, str]]] = {}
    stmt = (
        select(ChatReaction, User.name)
        .join(User, User.id == ChatReaction.user_id)
        .where(ChatReaction.message_id.in_(message_ids))
        .order_by(ChatReaction.created_at, ChatReaction.user_id)
    )
    for reaction, name in db.execute(stmt):
        found.setdefault(reaction.message_id, []).append((reaction, name))
    return found


def set_reaction(db: Session, user: User, message_id: uuid.UUID, emoji: str | None) -> None:
    """Add, replace or (with None) remove the caller's reaction."""
    if emoji is not None and emoji not in REACTION_EMOJIS:
        raise validation_error("emoji", "That reaction is not available.")
    if db.get(ChatMessage, message_id) is None:
        raise not_found("Message")
    if emoji is None:
        db.execute(
            delete(ChatReaction).where(
                ChatReaction.message_id == message_id, ChatReaction.user_id == user.id
            )
        )
    else:
        # An upsert, so two quick clicks cannot collide on the primary key.
        db.execute(
            insert(ChatReaction)
            .values(message_id=message_id, user_id=user.id, emoji=emoji)
            .on_conflict_do_update(
                index_elements=["message_id", "user_id"], set_={"emoji": emoji}
            )
        )
    db.commit()


def unread_count(db: Session, user: User) -> int:
    """Others' messages newer than `last_chat_read_at`; all of them if null (CHAT-008, OQ-60).
    Strictly newer: a message with exactly the read timestamp counts as read."""
    stmt = select(func.count()).select_from(ChatMessage).where(ChatMessage.sender_id != user.id)
    if user.last_chat_read_at is not None:
        stmt = stmt.where(ChatMessage.created_at > user.last_chat_read_at)
    return db.scalar(stmt)


def mark_read(db: Session, user: User) -> int:
    """Explicit "I have seen the chat" (CHAT-009). Returns a fresh unread count."""
    user.last_chat_read_at = func.now()  # database clock, the same one that stamps messages
    db.commit()
    return unread_count(db, user)
