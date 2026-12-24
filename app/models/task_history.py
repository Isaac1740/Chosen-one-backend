import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import TaskEventType, TaskStatus, sql_in


class TaskHistory(Base):
    """Append-only audit trail of task changes (DB-052)."""

    __tablename__ = "task_history"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tasks.id", name="fk_task_history_task_id_tasks", ondelete="RESTRICT"),
        nullable=False,
    )

    changed_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_task_history_changed_by_users", ondelete="RESTRICT"),
        nullable=False,
    )

    event_type: Mapped[str] = mapped_column(String(30), nullable=False)

    old_status: Mapped[str | None] = mapped_column(String(20), nullable=True)

    new_status: Mapped[str | None] = mapped_column(String(20), nullable=True)

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            f"event_type IN ({sql_in(TaskEventType)})", name="ck_task_history_event_type"
        ),
        CheckConstraint(
            f"old_status IS NULL OR old_status IN ({sql_in(TaskStatus)})",
            name="ck_task_history_old_status",
        ),
        CheckConstraint(
            f"new_status IS NULL OR new_status IN ({sql_in(TaskStatus)})",
            name="ck_task_history_new_status",
        ),
        Index("ix_task_history_task_id_changed_at", "task_id", "changed_at"),
    )
