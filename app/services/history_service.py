"""Append-only task history (FR-260..262, DB-052, DB-071).

`record` never commits: it runs inside the caller's transaction, so the history row and
the change it describes commit or roll back together. There is no update or delete here.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import TaskEventType
from app.models.task_history import TaskHistory
from app.models.user import User


def record(
    session: Session,
    task_id: uuid.UUID,
    changed_by: uuid.UUID,
    event_type: TaskEventType | str,
    old_status: str | None = None,
    new_status: str | None = None,
    notes: str | None = None,
) -> TaskHistory:
    row = TaskHistory(
        task_id=task_id,
        changed_by=changed_by,
        event_type=str(event_type),
        old_status=old_status,
        new_status=new_status,
        notes=notes,
        # clock_timestamp() moves within a transaction, so ordering is deterministic.
        changed_at=func.clock_timestamp(),
    )
    session.add(row)
    session.flush()
    return row


def list_for_task(
    session: Session, task_id: uuid.UUID, *, page: int = 1, page_size: int = 50
) -> tuple[list[tuple[TaskHistory, str]], int]:
    """Newest first. Returns ([(row, changed_by_name)], total)."""
    total = session.scalar(
        select(func.count()).select_from(TaskHistory).where(TaskHistory.task_id == task_id)
    )
    rows = session.execute(
        select(TaskHistory, User.name)
        .join(User, User.id == TaskHistory.changed_by)
        .where(TaskHistory.task_id == task_id)
        .order_by(TaskHistory.changed_at.desc(), TaskHistory.id)
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    return [(r, n) for r, n in rows], total or 0
