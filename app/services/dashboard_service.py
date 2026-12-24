"""Read-side task views (FR-220..237, FR-250..254, FR-320..325). `submitted` tasks appear only
in `submitted_tasks`, never in the two dashboards (AC-033)."""

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import permission_denied
from app.core import time as business_time
from app.models.client import Client
from app.models.enums import TaskStatus, UserRole
from app.models.task import Task
from app.models.user import User
from app.schemas.tasks import TaskOut
from app.services.task_service import UNFINISHED, build_out

SUBMITTED = TaskStatus.SUBMITTED.value
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


@dataclass
class AdminFilters:
    on_date: date | None = None
    status: str | None = None
    employee_id: uuid.UUID | None = None
    client_id: uuid.UUID | None = None
    search: str | None = None
    deleted: bool = False


def _base():
    return (
        select(Task, Client.name, User.name)
        .join(Client, Client.id == Task.client_id)
        .join(User, User.id == Task.assigned_to)
    )


def _like(text_value: str) -> str:
    escaped = text_value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def admin_tasks(db: Session, actor: User, filters: AdminFilters) -> list[TaskOut]:
    if actor.role != UserRole.ADMIN.value:
        raise permission_denied()
    stmt = _base()
    if filters.deleted:
        # Deleted view: soft-deleted tasks of any status; the status filter is ignored.
        stmt = stmt.where(Task.deleted_at.is_not(None))
        order = (Task.deleted_at.desc(), Task.id)
    else:
        stmt = stmt.where(Task.deleted_at.is_(None), Task.status != SUBMITTED)
        if filters.status:
            stmt = stmt.where(Task.status == filters.status)
        order = (Task.due_date.asc(), Task.updated_at.desc(), Task.id)
    if filters.on_date:
        stmt = stmt.where(Task.due_date == filters.on_date)  # exact date, no ranges (FR-320)
    if filters.employee_id:
        stmt = stmt.where(Task.assigned_to == filters.employee_id)
    if filters.client_id:
        stmt = stmt.where(Task.client_id == filters.client_id)
    if filters.search and filters.search.strip():
        pattern = _like(filters.search.strip())
        stmt = stmt.where(
            or_(
                Client.name.ilike(pattern, escape="\\"),
                Task.title.ilike(pattern, escape="\\"),
                User.name.ilike(pattern, escape="\\"),
                Task.notes.ilike(pattern, escape="\\"),
            )
        )
    today = business_time.business_today()
    return [build_out(t, c, u, today) for t, c, u in db.execute(stmt.order_by(*order)).all()]


def employee_tasks(db: Session, actor: User, on_date: date | None = None) -> list[TaskOut]:
    if actor.role != UserRole.EMPLOYEE.value:
        raise permission_denied()
    today = business_time.business_today()
    stmt = _base().where(
        Task.assigned_to == actor.id,  # always the caller, never a client-supplied id (API-012)
        Task.deleted_at.is_(None),
        Task.status != SUBMITTED,
    )
    if on_date is not None:
        stmt = stmt.where(Task.due_date == on_date)  # exact date, no carry-over (FR-325)
    else:
        stmt = stmt.where(
            or_(
                Task.due_date == today,
                and_(Task.due_date < today, Task.status.in_(UNFINISHED)),
            )
        )
    stmt = stmt.order_by(Task.due_date.asc(), Task.updated_at.desc(), Task.id)
    return [build_out(t, c, u, today) for t, c, u in db.execute(stmt).all()]


def submitted_tasks(
    db: Session,
    actor: User,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
    employee_id: uuid.UUID | None = None,
    client_id: uuid.UUID | None = None,
) -> tuple[list[TaskOut], int]:
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    page = max(page, 1)
    conditions = [Task.status == SUBMITTED, Task.deleted_at.is_(None)]
    if actor.role == UserRole.ADMIN.value:
        if employee_id:
            conditions.append(Task.assigned_to == employee_id)
    else:
        conditions.append(Task.assigned_to == actor.id)  # employee_id is ignored
    if client_id:
        conditions.append(Task.client_id == client_id)
    total = db.scalar(select(func.count()).select_from(Task).where(*conditions)) or 0
    rows = db.execute(
        _base()
        .where(*conditions)
        .order_by(Task.submitted_at.desc(), Task.id)
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    today = business_time.business_today()
    return [build_out(t, c, u, today) for t, c, u in rows], total
