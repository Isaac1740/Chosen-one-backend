"""Task writes (FR-240..244, FR-300..313, FR-331). Every write adds exactly one history row in
the same transaction and commits once; a no-op writes nothing (D-11)."""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.api.deps import forbid_or_not_found, not_found, permission_denied
from app.core import time as business_time
from app.core.errors import AppError, validation_error
from app.models.client import Client
from app.models.enums import TaskEventType, TaskStatus, UserRole
from app.models.task import Task
from app.models.user import User
from app.schemas.tasks import TaskOut
from app.services import history_service

UNFINISHED = (TaskStatus.SCRIPT_WRITING.value, TaskStatus.SHOOTING.value, TaskStatus.EDITING.value)
# Employees move one stage forward only (FR-302).
FORWARD = {"script_writing": "shooting", "shooting": "editing", "editing": "done"}
# The one step back an employee may take, to undo a mistaken "done".
UNDO = {"done": "editing"}
VALID_STATUSES = {s.value for s in TaskStatus}


def _require_admin(actor: User) -> None:
    if actor.role != UserRole.ADMIN.value:
        raise permission_denied()


def build_out(task: Task, client_name: str, assignee_name: str, today: date | None = None) -> TaskOut:
    today = today or business_time.business_today()
    return TaskOut(
        id=task.id, title=task.title, client_id=task.client_id, client_name=client_name,
        assigned_to=task.assigned_to, assignee_name=assignee_name, due_date=task.due_date,
        status=task.status, notes=task.notes, created_by=task.created_by,
        completed_at=task.completed_at, submitted_at=task.submitted_at, deleted_at=task.deleted_at,
        created_at=task.created_at, updated_at=task.updated_at,
        # Overdue = past due date and not finished (carry-over definition, FR-232).
        overdue=task.due_date < today and task.status in UNFINISHED,
    )


def to_out(db: Session, task: Task) -> TaskOut:
    client = db.get(Client, task.client_id)
    assignee = db.get(User, task.assigned_to)
    return build_out(task, client.name, assignee.name)


def _check_client(db: Session, client_id: uuid.UUID) -> Client:
    client = db.get(Client, client_id)
    if client is None:
        raise validation_error("client_id", "Client does not exist.")
    if not client.is_active:
        raise validation_error("client_id", "Client is inactive.")
    return client


def _check_assignee(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise validation_error("assigned_to", "Assignee does not exist.")
    if user.role != UserRole.EMPLOYEE.value:
        raise validation_error("assigned_to", "Tasks can only be assigned to employees.")
    if not user.is_active or user.password_hash is None:
        raise validation_error("assigned_to", "Assignee must be an active employee.")
    return user


def _apply_status(task: Task, new_status: str, now: datetime) -> None:
    """Keep completed_at / submitted_at consistent with status (FR-310..313, OQ-40, DB-030)."""
    task.status = new_status
    if new_status == TaskStatus.SUBMITTED.value:
        task.submitted_at = now
        if task.completed_at is None:  # direct submit sets it; an existing one is kept
            task.completed_at = now
        return
    task.submitted_at = None  # reopening clears it
    if new_status == TaskStatus.DONE.value:
        if task.completed_at is None:
            task.completed_at = now
    else:
        task.completed_at = None


def _load(db: Session, task_id: uuid.UUID) -> Task:
    task = db.get(Task, task_id, with_for_update=True)
    if task is None:
        raise not_found("Task")
    return task


def _deleted_error() -> AppError:
    return AppError(409, "task_deleted", "A deleted task cannot be changed. Restore it first.")


def create(
    db: Session,
    actor: User,
    title: str,
    client_id: uuid.UUID,
    assigned_to: uuid.UUID,
    due_date: date,
    notes: str | None = None,
    status: str | None = None,
) -> Task:
    _require_admin(actor)
    status = status or TaskStatus.SCRIPT_WRITING.value
    if status not in VALID_STATUSES:
        raise validation_error("status", "Invalid status.")
    _check_client(db, client_id)
    _check_assignee(db, assigned_to)
    task = Task(
        title=title, client_id=client_id, assigned_to=assigned_to, due_date=due_date,
        notes=notes, created_by=actor.id, status=TaskStatus.SCRIPT_WRITING.value,
    )
    _apply_status(task, status, datetime.now(UTC))
    db.add(task)
    db.flush()
    history_service.record(db, task.id, actor.id, TaskEventType.CREATED, new_status=status)
    db.commit()
    return task


def update(db: Session, actor: User, task_id: uuid.UUID, fields: dict) -> Task:
    """Non-status fields only. `fields` holds only the keys the caller sent."""
    _require_admin(actor)
    allowed = {"title", "client_id", "assigned_to", "due_date", "notes"}
    if set(fields) - allowed:
        raise validation_error("status", "Use the status endpoint to change status.")
    task = _load(db, task_id)
    if task.deleted_at is not None:
        raise _deleted_error()
    for required in ("title", "client_id", "assigned_to", "due_date"):
        if required in fields and fields[required] is None:
            raise validation_error(required, "This field cannot be empty.")

    changes: list[str] = []
    changed_keys: set[str] = set()
    if "client_id" in fields and fields["client_id"] != task.client_id:
        old = db.get(Client, task.client_id)
        new = _check_client(db, fields["client_id"])
        changes.append(f"client: {old.name} -> {new.name}")
        task.client_id = new.id
        changed_keys.add("client_id")
    if "assigned_to" in fields and fields["assigned_to"] != task.assigned_to:
        old_user = db.get(User, task.assigned_to)
        new_user = _check_assignee(db, fields["assigned_to"])
        changes.append(f"assignee: {old_user.name} -> {new_user.name}")
        task.assigned_to = new_user.id
        changed_keys.add("assigned_to")
    if "title" in fields and fields["title"] != task.title:
        changes.append("title changed")
        task.title = fields["title"]
        changed_keys.add("title")
    if "due_date" in fields and fields["due_date"] != task.due_date:
        changes.append(f"due date: {task.due_date.isoformat()} -> {fields['due_date'].isoformat()}")
        task.due_date = fields["due_date"]
        changed_keys.add("due_date")
    if "notes" in fields and fields["notes"] != task.notes:
        changes.append("notes changed")
        task.notes = fields["notes"]
        changed_keys.add("notes")

    if not changed_keys:  # no-op: no history row, nothing to save (D-11)
        db.rollback()
        return task
    event = (
        TaskEventType.REASSIGNED if changed_keys == {"assigned_to"} else TaskEventType.EDITED
    )
    db.flush()
    history_service.record(db, task.id, actor.id, event, notes="; ".join(changes))
    db.commit()
    return task


def change_status(db: Session, actor: User, task_id: uuid.UUID, new_status: str) -> Task:
    if new_status not in VALID_STATUSES:
        raise validation_error("status", "Invalid status.")
    task = _load(db, task_id)
    is_admin = actor.role == UserRole.ADMIN.value

    if not is_admin:
        # Employee: only their own, non-deleted task; deleted tasks look nonexistent (ROLE-012).
        forbid_or_not_found(actor, task.assigned_to, what="Task")
        if task.deleted_at is not None:
            raise not_found("Task")
        allowed = (task.status, FORWARD.get(task.status), UNDO.get(task.status))
        if new_status not in allowed:
            raise AppError(
                403, "transition_not_allowed",
                "You can only move your own task forward one stage, or reopen a done one.",
            )
    elif task.deleted_at is not None:
        raise _deleted_error()

    if new_status == task.status:  # same status: no-op, no history row (D-11)
        db.rollback()
        return task

    old_status = task.status
    _apply_status(task, new_status, datetime.now(UTC))
    db.flush()
    event = (
        TaskEventType.SUBMITTED
        if new_status == TaskStatus.SUBMITTED.value
        else TaskEventType.STATUS_CHANGED
    )
    history_service.record(
        db, task.id, actor.id, event, old_status=old_status, new_status=new_status
    )
    db.commit()
    return task


def soft_delete(db: Session, actor: User, task_id: uuid.UUID) -> Task:
    _require_admin(actor)
    task = _load(db, task_id)
    if task.deleted_at is not None:  # already deleted: no change, no history
        db.rollback()
        return task
    task.deleted_at = datetime.now(UTC)
    db.flush()
    history_service.record(db, task.id, actor.id, TaskEventType.DELETED)
    db.commit()
    return task


def restore(db: Session, actor: User, task_id: uuid.UUID) -> Task:
    _require_admin(actor)
    task = _load(db, task_id)
    if task.deleted_at is None:
        db.rollback()
        return task
    task.deleted_at = None
    db.flush()
    history_service.record(db, task.id, actor.id, TaskEventType.RESTORED)
    db.commit()
    return task


def get_for_user(db: Session, actor: User, task_id: uuid.UUID) -> Task:
    """Admin: any task. Employee: own, non-deleted only; otherwise 404 (ROLE-012)."""
    task = db.get(Task, task_id)
    if task is None:
        raise not_found("Task")
    if actor.role != UserRole.ADMIN.value:
        forbid_or_not_found(actor, task.assigned_to, what="Task")
        if task.deleted_at is not None:
            raise not_found("Task")
    return task
