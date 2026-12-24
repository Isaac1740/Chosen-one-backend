import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import TaskStatus, sql_in
from app.models.timestamped import Timestamped


class Task(Timestamped, Base):
    __tablename__ = "tasks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("clients.id", name="fk_tasks_client_id_clients", ondelete="RESTRICT"),
        nullable=False,
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)

    assigned_to: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_tasks_assigned_to_users", ondelete="RESTRICT"),
        nullable=False,
    )

    due_date: Mapped[date] = mapped_column(Date, nullable=False)

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=TaskStatus.SCRIPT_WRITING.value,
        server_default=TaskStatus.SCRIPT_WRITING.value,
    )

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_tasks_created_by_users", ondelete="RESTRICT"),
        nullable=False,
    )

    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in(TaskStatus)})", name="ck_tasks_status"),
        CheckConstraint("char_length(btrim(title)) > 0", name="ck_tasks_title_not_blank"),
        # DB-030: submitted status and submitted_at move together.
        CheckConstraint(
            "(status = 'submitted') = (submitted_at IS NOT NULL)",
            name="ck_tasks_submitted_consistent",
        ),
        # DB-031: partial indexes for the dashboards and the Submitted page.
        Index(
            "ix_tasks_assigned_to_due_date_open",
            "assigned_to",
            "due_date",
            postgresql_where=text("deleted_at IS NULL AND status <> 'submitted'"),
        ),
        Index(
            "ix_tasks_due_date_open",
            "due_date",
            postgresql_where=text("deleted_at IS NULL AND status <> 'submitted'"),
        ),
        Index(
            "ix_tasks_assigned_to_submitted_at",
            "assigned_to",
            text("submitted_at DESC"),
            postgresql_where=text("status = 'submitted' AND deleted_at IS NULL"),
        ),
        Index("ix_tasks_client_id", "client_id"),
    )
