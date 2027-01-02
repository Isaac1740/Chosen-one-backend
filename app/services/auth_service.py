"""Login, refresh, logout and invitation acceptance (SEC-021, FR-204..207, OQ-44/45)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.errors import AppError
from app.core.rate_limit import login_limiter
from app.models.user import User
from app.services.invitation_service import find_pending_by_token, invalid_invitation


@dataclass(frozen=True)
class TokenPair:
    user: User
    access_token: str
    refresh_token: str


def normalize_email(email: str) -> str:
    return email.strip().lower()


def invalid_credentials() -> AppError:
    return AppError(401, "invalid_credentials", "Invalid email or password.")


def unauthorized() -> AppError:
    return AppError(401, "unauthorized", "Authentication required.")


def _issue(user: User) -> TokenPair:
    return TokenPair(user, security.create_access_token(user), security.create_refresh_token(user))


def login(db: Session, email: str, password: str, *, client_ip: str = "unknown") -> TokenPair:
    email = normalize_email(email)
    if login_limiter.is_blocked(email, client_ip):
        raise AppError(429, "too_many_requests", "Too many failed attempts. Try again later.")

    user = db.scalar(select(User).where(func.lower(User.email) == email))
    # Unknown, pending (no password), deactivated and wrong password all look the same (SEC-021).
    if user is None or user.password_hash is None:
        security.burn_password_check(password)
        ok = False
    else:
        ok = security.verify_password(password, user.password_hash) and user.is_active

    if not ok:
        login_limiter.record_failure(email, client_ip)
        raise invalid_credentials()

    login_limiter.reset(email, client_ip)
    return _issue(user)


def user_from_token(db: Session, token: str, token_type: security.TokenType) -> User:
    """Decode a token and load the user, checking is_active and token_version (SEC-043)."""
    try:
        claims = security.decode_token(token, token_type)
    except security.TokenError:
        raise unauthorized() from None
    return current_user(db, claims.user_id, claims.version)


def current_user(db: Session, user_id: uuid.UUID, version: int) -> User:
    """The user, if they may still use a session issued at this token_version."""
    user = db.get(User, user_id)
    if (
        user is None
        or not user.is_active
        or user.password_hash is None
        or user.token_version != version
    ):
        raise unauthorized()
    return user


def refresh(db: Session, refresh_token: str) -> TokenPair:
    """Rotate: new access token and a new refresh token with a fresh expiry (OQ-44).
    The old refresh token stays valid until it expires or token_version changes."""
    user = user_from_token(db, refresh_token, "refresh")
    return _issue(user)


def logout(db: Session, user: User) -> None:
    """Invalidates every token of this user on all devices (OQ-45, SEC-042)."""
    user.token_version += 1
    db.commit()


def accept_invitation(db: Session, token: str, password: str) -> User:
    try:
        security.validate_password_policy(password)
    except ValueError as exc:
        raise AppError(
            422, "validation_error", "Some fields are invalid.",
            [{"field": "password", "message": str(exc)}],
        ) from None

    user = find_pending_by_token(db, token, lock=True)
    user.password_hash = security.hash_password(password)
    user.invitation_token_hash = None
    user.invitation_expires_at = None
    user.last_chat_read_at = datetime.now(UTC)  # D-17
    db.commit()
    return user


__all__ = [
    "TokenPair", "accept_invitation", "current_user", "invalid_invitation", "login", "logout",
    "normalize_email", "refresh", "user_from_token",
]
