"""Value sets shared by models and (later) services.

Stored as varchar + CHECK, not native Postgres enums (decision D-10, OQ-50).
"""

from collections.abc import Iterable
from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    EMPLOYEE = "employee"


class TaskStatus(StrEnum):
    SCRIPT_WRITING = "script_writing"
    SHOOTING = "shooting"
    EDITING = "editing"
    DONE = "done"
    SUBMITTED = "submitted"


class TaskEventType(StrEnum):
    CREATED = "created"
    STATUS_CHANGED = "status_changed"
    SUBMITTED = "submitted"
    REASSIGNED = "reassigned"
    EDITED = "edited"
    DELETED = "deleted"
    RESTORED = "restored"


def sql_in(values: Iterable[str]) -> str:
    """Render values as a SQL list for CHECK constraints: 'a', 'b'."""
    return ", ".join(f"'{value}'" for value in values)
