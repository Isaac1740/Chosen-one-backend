import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

MESSAGE_MAX_LENGTH = 2000  # D-13, OQ-54 default


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    sender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_chat_messages_sender_id_users", ondelete="RESTRICT"),
        nullable=False,
    )

    message: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("char_length(btrim(message)) > 0", name="ck_chat_messages_not_blank"),
        CheckConstraint(
            f"char_length(message) <= {MESSAGE_MAX_LENGTH}", name="ck_chat_messages_max_length"
        ),
        # DB-060: history ordered by (created_at, id).
        Index("ix_chat_messages_created_at_id", text("created_at DESC"), text("id DESC")),
    )
