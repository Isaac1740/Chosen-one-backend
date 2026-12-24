import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
StatusValue = Literal["script_writing", "shooting", "editing", "done", "submitted"]
OpenStatusValue = Literal["script_writing", "shooting", "editing", "done"]  # no `submitted` (FR-225)

NOTES_MAX = 5000


def _clean_notes(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if len(value) > NOTES_MAX:
        raise ValueError(f"Notes must be at most {NOTES_MAX} characters.")
    return value or None


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    client_id: uuid.UUID
    assigned_to: uuid.UUID
    due_date: date
    notes: str | None = None
    status: StatusValue = "script_writing"

    _notes = field_validator("notes")(_clean_notes)


class TaskUpdate(BaseModel):
    """Non-status fields only; status goes through POST /tasks/{id}/status."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    client_id: uuid.UUID | None = None
    assigned_to: uuid.UUID | None = None
    due_date: date | None = None
    notes: str | None = None

    _notes = field_validator("notes")(_clean_notes)


class StatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: StatusValue


class TaskOut(BaseModel):
    id: uuid.UUID
    title: str
    client_id: uuid.UUID
    client_name: str
    assigned_to: uuid.UUID
    assignee_name: str
    due_date: date
    status: str
    notes: str | None
    created_by: uuid.UUID
    completed_at: datetime | None
    submitted_at: datetime | None
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    overdue: bool


class SubmittedPage(BaseModel):
    items: list[TaskOut]
    page: int
    page_size: int
    total: int


class HistoryOut(BaseModel):
    id: uuid.UUID
    event_type: str
    old_status: str | None
    new_status: str | None
    notes: str | None
    changed_by: uuid.UUID
    changed_by_name: str
    changed_at: datetime


class HistoryPage(BaseModel):
    items: list[HistoryOut]
    page: int
    page_size: int
    total: int


