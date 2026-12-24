"""Auth dependencies and the 403-vs-404 helpers (SEC-043, ROLE-011, ROLE-012)."""

import uuid

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.cookies import ACCESS_COOKIE, REFRESH_COOKIE
from app.core.errors import AppError
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.services import auth_service


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise auth_service.unauthorized()
    return auth_service.user_from_token(db, token, "access")


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.ADMIN.value:
        raise permission_denied()
    return user


def require_employee(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.EMPLOYEE.value:
        raise permission_denied()
    return user


def get_user_for_logout(request: Request, db: Session = Depends(get_db)) -> User:
    """Valid access token, or else a valid refresh token (expired access must still log out)."""
    access = request.cookies.get(ACCESS_COOKIE)
    if access:
        try:
            return auth_service.user_from_token(db, access, "access")
        except AppError:
            pass
    refresh = request.cookies.get(REFRESH_COOKIE)
    if not refresh:
        raise auth_service.unauthorized()
    return auth_service.user_from_token(db, refresh, "refresh")


def permission_denied() -> AppError:
    """403: authenticated but not allowed (ROLE-012)."""
    return AppError(403, "forbidden", "You do not have permission to do this.")


def not_found(what: str = "Resource") -> AppError:
    """404: also used to hide that a resource exists (ROLE-012)."""
    return AppError(404, "not_found", f"{what} not found.")


def forbid_or_not_found(
    user: User, owner_id: uuid.UUID | None, *, what: str = "Resource"
) -> None:
    """For an owned resource: admins pass; an employee who is not the owner gets 404
    (so existence is not revealed). Use `permission_denied()` for plain permission failures."""
    if user.role == UserRole.ADMIN.value:
        return
    if owner_id is None or owner_id != user.id:
        raise not_found(what)
