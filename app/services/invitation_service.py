"""Invitation lifecycle (FR-200..205, AC-070, AC-079). Called by admin routes in Phase 3."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.core.errors import AppError
from app.models.enums import UserRole
from app.models.user import User


@dataclass(frozen=True)
class InvitationResult:
    user: User
    token: str  # plaintext, returned exactly once
    path: str
    link: str


def invalid_invitation() -> AppError:
    """One generic error for expired, used, revoked and unknown tokens (FR-204)."""
    return AppError(400, "invalid_invitation", "This invitation link is invalid or has expired.")


def build_path(token: str) -> str:
    return f"/accept-invitation/{token}"


def build_link(token: str) -> str:
    return f"{settings.FRONTEND_BASE_URL}{build_path(token)}"


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _new_token_fields(user: User) -> str:
    token = security.generate_invitation_token()
    now = datetime.now(UTC)
    user.invitation_token_hash = security.hash_invitation_token(token)
    user.invitation_expires_at = now + timedelta(hours=settings.INVITATION_EXPIRE_HOURS)
    user.invited_at = now
    return token


def _result(user: User, token: str) -> InvitationResult:
    return InvitationResult(user, token, build_path(token), build_link(token))


def _get_pending(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id, with_for_update=True)
    if user is None:
        raise AppError(404, "not_found", "User not found.")
    if user.password_hash is not None:
        raise AppError(409, "not_pending", "This user has already set a password.")
    return user


def invite(db: Session, name: str, email: str) -> InvitationResult:
    """Create a pending employee (ROLE-025). Admin-only at the route level (Phase 3)."""
    email = _normalize_email(email)
    name = name.strip()
    if not 1 <= len(name) <= 100:
        raise AppError(
            422, "validation_error", "Some fields are invalid.",
            [{"field": "name", "message": "Name must be 1 to 100 characters."}],
        )
    exists = db.scalar(select(User.id).where(func.lower(User.email) == email))
    duplicate = AppError(409, "email_in_use", "A user with this email already exists.")
    if exists is not None:
        raise duplicate
    user = User(name=name, email=email, role=UserRole.EMPLOYEE.value, is_active=True,
                password_hash=None, token_version=0)
    token = _new_token_fields(user)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise duplicate from None
    return _result(user, token)


def resend(db: Session, user_id: uuid.UUID) -> InvitationResult:
    """New token and expiry; the old token stops working because its hash is overwritten."""
    user = _get_pending(db, user_id)
    token = _new_token_fields(user)
    db.commit()
    return _result(user, token)


def revoke(db: Session, user_id: uuid.UUID) -> None:
    """Delete the pending row (DB-014 exception, AC-079). Never deletes a user with a password."""
    user = _get_pending(db, user_id)
    try:
        db.delete(user)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "conflict", "This user cannot be revoked.") from None


def find_pending_by_token(db: Session, token: str, *, lock: bool = False) -> User:
    stmt = select(User).where(User.invitation_token_hash == security.hash_invitation_token(token))
    if lock:
        stmt = stmt.with_for_update()
    user = db.scalar(stmt)
    if (
        user is None
        or user.password_hash is not None
        or not security.invitation_token_matches(token, user.invitation_token_hash)
        or user.invitation_expires_at is None
        or user.invitation_expires_at <= datetime.now(UTC)
    ):
        raise invalid_invitation()
    return user


def validate(db: Session, token: str) -> User:
    return find_pending_by_token(db, token)
