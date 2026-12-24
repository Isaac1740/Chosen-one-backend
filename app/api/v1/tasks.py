"""Task routes (FR-240..264, FR-300..303). Permission lives in dependencies and services."""

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.core.errors import AppError
from app.db.session import get_db
from app.models.task import Task
from app.models.user import User
from app.schemas.tasks import HistoryOut, HistoryPage, StatusChange, TaskCreate, TaskOut, TaskUpdate
from app.services import history_service, task_service
from app.services.dashboard_service import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskOut, status_code=201)
def create_task(body: TaskCreate, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    task = task_service.create(db, actor, **body.model_dump())
    return task_service.to_out(db, task)


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: uuid.UUID, actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return task_service.to_out(db, task_service.get_for_user(db, actor, task_id))


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: uuid.UUID, body: TaskUpdate, actor: User = Depends(require_admin), db: Session = Depends(get_db)
):
    task = task_service.update(db, actor, task_id, body.model_dump(exclude_unset=True))
    return task_service.to_out(db, task)


@router.delete("/{task_id}", status_code=204)
def delete_task(task_id: uuid.UUID, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    task_service.soft_delete(db, actor, task_id)
    return Response(status_code=204)


@router.post("/{task_id}/restore", response_model=TaskOut)
def restore_task(task_id: uuid.UUID, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    return task_service.to_out(db, task_service.restore(db, actor, task_id))


@router.post("/{task_id}/status", response_model=TaskOut)
def change_status(
    task_id: uuid.UUID, body: StatusChange, actor: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return task_service.to_out(db, task_service.change_status(db, actor, task_id, body.status))


@router.get("/{task_id}/history", response_model=HistoryPage)
def task_history(
    task_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if db.get(Task, task_id) is None:
        raise AppError(404, "not_found", "Task not found.")
    rows, total = history_service.list_for_task(db, task_id, page=page, page_size=page_size)
    items = [
        HistoryOut(
            id=r.id, event_type=r.event_type, old_status=r.old_status, new_status=r.new_status,
            notes=r.notes, changed_by=r.changed_by, changed_by_name=name, changed_at=r.changed_at,
        )
        for r, name in rows
    ]
    return HistoryPage(items=items, page=page, page_size=page_size, total=total)
