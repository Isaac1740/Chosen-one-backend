"""Dashboards and the Submitted list (FR-220..237, FR-250..254)."""

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin, require_employee
from app.db.session import get_db
from app.models.user import User
from app.schemas.tasks import OpenStatusValue, SubmittedPage, TaskOut
from app.services import dashboard_service as svc

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard/tasks", response_model=list[TaskOut])
def admin_tasks(
    date: date | None = None,
    status: OpenStatusValue | None = None,  # `submitted` is not an option (FR-225)
    employee_id: uuid.UUID | None = None,
    client_id: uuid.UUID | None = None,
    search: str | None = Query(None, max_length=200),
    deleted: bool = False,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    filters = svc.AdminFilters(date, status, employee_id, client_id, search, deleted)
    return svc.admin_tasks(db, actor, filters)


@router.get("/dashboard/my-tasks", response_model=list[TaskOut])
def my_tasks(
    date: date | None = None,
    actor: User = Depends(require_employee),
    db: Session = Depends(get_db),
):
    return svc.employee_tasks(db, actor, date)


@router.get("/submitted-tasks", response_model=SubmittedPage)
def submitted_tasks(
    page: int = Query(1, ge=1),
    page_size: int = Query(svc.DEFAULT_PAGE_SIZE, ge=1, le=svc.MAX_PAGE_SIZE),
    employee_id: uuid.UUID | None = None,
    client_id: uuid.UUID | None = None,
    actor: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items, total = svc.submitted_tasks(db, actor, page, page_size, employee_id, client_id)
    return SubmittedPage(items=items, page=page, page_size=page_size, total=total)
