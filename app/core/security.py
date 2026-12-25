"""Password hashing, JWTs and invitation tokens (SEC-001/002/007/020/030..032/040)."""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import settings
from app.models.user import User

TokenType = Literal["access", "refresh"]

# --- Passwords (SEC-020, OQ-46, OQ-24) -------------------------------------------------------

PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 128

# Argon2id with the argon2-cffi defaults (RFC 9106 low-memory profile), stated explicitly.
_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)


def validate_password_policy(password: str) -> str:
    """Length 10..128, no composition rules (OQ-24). Raises ValueError."""
    if not (PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH):
        raise ValueError(
            f"Password must be between {PASSWORD_MIN_LENGTH} and {PASSWORD_MAX_LENGTH} characters."
        )
    return password


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


# A real hash to verify against when the account does not exist, so timing does not reveal it.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def burn_password_check(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


# --- JWT (SEC-001/002/007/040) ---------------------------------------------------------------


class TokenError(Exception):
    """The token is missing a claim, expired, forged, or of the wrong type."""


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    version: int
    type: str
    expires_at: datetime


def _lifetime(token_type: TokenType) -> timedelta:
    if token_type == "access":
        return timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)


def create_token(user: User, token_type: TokenType, *, now: datetime | None = None) -> str:
    issued = now or datetime.now(UTC)
    payload = {
        "sub": str(user.id),
        "ver": user.token_version,
        "typ": token_type,
        "iat": int(issued.timestamp()),
        "exp": int((issued + _lifetime(token_type)).timestamp()),
        # Makes every token unique, so a rotated refresh token always differs from the old one.
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_access_token(user: User, *, now: datetime | None = None) -> str:
    return create_token(user, "access", now=now)


def create_refresh_token(user: User, *, now: datetime | None = None) -> str:
    return create_token(user, "refresh", now=now)


def decode_token(token: str, expected_type: TokenType) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "ver", "typ", "iat", "exp"]},
        )
        if payload["typ"] != expected_type:
            raise TokenError("wrong token type")
        version = payload["ver"]
        if not isinstance(version, int) or isinstance(version, bool):
            raise TokenError("bad version")
        return TokenClaims(
            user_id=uuid.UUID(payload["sub"]),
            version=version,
            type=payload["typ"],
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise TokenError(str(exc)) from None


# --- Invitation tokens (SEC-030..032) --------------------------------------------------------


def generate_invitation_token() -> str:
    """256 bits of entropy, URL-safe."""
    return secrets.token_urlsafe(32)


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def invitation_token_matches(token: str, stored_hash: str | None) -> bool:
    if not stored_hash:
        return False
    return hmac.compare_digest(hash_invitation_token(token), stored_hash)
