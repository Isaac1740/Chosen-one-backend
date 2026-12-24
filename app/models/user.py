import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import UserRole, sql_in
from app.models.timestamped import Timestamped


class User(Timestamped, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    name: Mapped[str] = mapped_column(String(100), nullable=False)

    email: Mapped[str] = mapped_column(String(255), nullable=False)

    # NULL while an invitation is pending (C-02, DB-013).
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=UserRole.EMPLOYEE.value,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    token_version: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    invitation_token_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    invitation_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    invited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    last_chat_read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(f"role IN ({sql_in(UserRole)})", name="ck_users_role"),
        # DB-012: an active account without a password must be a pending invitation.
        CheckConstraint(
            "NOT (is_active AND password_hash IS NULL) OR invitation_token_hash IS NOT NULL",
            name="ck_users_pending_has_invitation",
        ),
        Index("uq_users_email_lower", text("lower(email)"), unique=True),
        Index(
            "ix_users_invitation_token_hash",
            "invitation_token_hash",
            postgresql_where=text("invitation_token_hash IS NOT NULL"),
        ),
        Index("ix_users_role_is_active", "role", "is_active"),
    )
