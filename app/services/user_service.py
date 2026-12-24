"""User administration (FR-210..213, ROLE-020..025, DB-015, DB-071). Admin actor required."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import not_found, permission_denied
from app.core.errors import AppError
from app.models.enums import UserRole
from app.models.user import User
from app.ws import manager


def _require_admin(actor: User) -> None:
    if actor.role != UserRole.ADMIN.value:
        raise permission_denied()


def to_safe(user: User) -> dict:
    """Plain dict of the safe fields plus the derived `pending` flag."""
    return {
        "id": user.id, "name": user.name, "email": user.email, "role": user.role,
        "is_active": user.is_active, "pending": user.password_hash is None,
        "invited_at": user.invited_at, "created_at": user.created_at, "updated_at": user.updated_at,
    }


def list_users(db: Session, actor: User) -> list[User]:
    """All users, pending ones included (so the admin can resend or revoke them)."""
    _require_admin(actor)
    return list(db.scalars(select(User).order_by(User.created_at, User.name, User.id)))


def _lock_admins(db: Session) -> list[User]:
    """Lock every admin row, in id order, so concurrent deactivations serialise (DB-015)."""
    return list(
        db.scalars(
            select(User)
            .where(User.role == UserRole.ADMIN.value)
            .order_by(User.id)
            .with_for_update()
        )
    )


def _load_target(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id, with_for_update=True)
    if user is None:
        raise not_found("User")
    return user


def deactivate(db: Session, actor: User, user_id: uuid.UUID) -> User:
    _require_admin(actor)
    admins = _lock_admins(db)  # lock first, then check, then write
    target = _load_target(db, user_id)

    # Each guard is independent defence in depth (ROLE-023). Each leaves state unchanged.
    if target.id == actor.id:
        raise AppError(403, "cannot_deactivate_self", "You cannot deactivate your own account.")
    if target.role == UserRole.ADMIN.value and target.is_active:
        others = [a for a in admins if a.is_active and a.id != target.id]
        if not others:
            raise AppError(
                409, "last_active_admin", "The last active admin cannot be deactivated."
            )
    if target.role == UserRole.ADMIN.value:
        raise AppError(
            403, "cannot_deactivate_admin",
            "Admins cannot be deactivated in the app. Use the owner command.",
        )
    if target.password_hash is None:
        raise AppError(
            409, "user_pending", "This user has not accepted the invitation. Revoke it instead."
        )

    if target.is_active:  # already inactive: idempotent, no second token bump (FR-213)
        target.is_active = False
        target.token_version += 1  # same transaction as is_active (FR-211, DB-071)
    db.commit()
    # After commit only: a rollback must never close sockets for state that did not persist.
    manager.connection_manager.close_user(target.id)
    return target


def reactivate(db: Session, actor: User, user_id: uuid.UUID) -> User:
    _require_admin(actor)
    target = _load_target(db, user_id)
    if target.role == UserRole.ADMIN.value:
        raise AppError(
            403, "cannot_reactivate_admin",
            "Admins cannot be reactivated in the app. Use the owner command.",
        )
    if not target.is_active:
        # Password and token_version untouched: old tokens stay invalid (FR-212).
        target.is_active = True
    db.commit()
    return target
