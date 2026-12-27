import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

REACTION_EMOJIS = ("👍", "❤️", "😂", "😮", "😢", "🙏")


class ChatReaction(Base):
    """One reaction per user per message; reacting again replaces it."""

    __tablename__ = "chat_reactions"

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "chat_messages.id", name="fk_chat_reactions_message_id_chat_messages", ondelete="CASCADE"
        ),
        primary_key=True,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_chat_reactions_user_id_users", ondelete="CASCADE"),
        primary_key=True,
    )

    emoji: Mapped[str] = mapped_column(nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("char_length(emoji) BETWEEN 1 AND 8", name="ck_chat_reactions_emoji_length"),
    )
