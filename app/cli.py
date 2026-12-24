"""Owner-run commands, executed outside the web app (FR-115, ROLE-024, ROLE-025, D-20).

    python -m app.cli create-first-admin [--name N] [--email E]
    python -m app.cli create-admin       [--name N] [--email E]
    python -m app.cli set-admin-active --email E --active true|false

Name, email and password come from flags or env/.env (ADMIN_NAME, ADMIN_EMAIL, ADMIN_PASSWORD);
the password is never a flag. If it is not set anywhere, it is prompted for without echo.
Exit codes: 0 success, 1 refused, 2 invalid input.
"""

import argparse
import getpass
import sys
from datetime import UTC, datetime

from pydantic import TypeAdapter, ValidationError
from pydantic.networks import EmailStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.models.enums import UserRole
from app.models.user import User


class CliError(Exception):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def _clean_email(email: str | None) -> str:
    if not email:
        raise CliError("An email is required (--email or ADMIN_EMAIL).", 2)
    try:
        return TypeAdapter(EmailStr).validate_python(email.strip()).lower()
    except ValidationError:
        raise CliError("The email address is not valid.", 2) from None


def _find(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(func.lower(User.email) == email))


def _make_admin(db: Session, name: str | None, email: str | None, password: str | None) -> User:
    name = (name or "").strip()
    if not 1 <= len(name) <= 100:
        raise CliError("A name of 1 to 100 characters is required (--name or ADMIN_NAME).", 2)
    email = _clean_email(email)
    if not password:
        raise CliError("A password is required (ADMIN_PASSWORD or the prompt).", 2)
    try:
        security.validate_password_policy(password)
    except ValueError as exc:
        raise CliError(str(exc), 2) from None
    if _find(db, email) is not None:
        raise CliError("A user with this email already exists.")
    admin = User(
        name=name,
        email=email,
        password_hash=security.hash_password(password),
        role=UserRole.ADMIN.value,
        is_active=True,
        token_version=0,
        last_chat_read_at=datetime.now(UTC),
    )
    db.add(admin)
    db.commit()
    return admin


def create_first_admin(db: Session, name: str | None, email: str | None, password: str | None) -> User:
    """Refuses if any admin exists, active or not (AC-071)."""
    if db.scalar(select(User.id).where(User.role == UserRole.ADMIN.value).limit(1)) is not None:
        raise CliError("An admin already exists. Use create-admin to add another.")
    return _make_admin(db, name, email, password)


def create_admin(db: Session, name: str | None, email: str | None, password: str | None) -> User:
    return _make_admin(db, name, email, password)


def set_admin_active(db: Session, email: str | None, active: bool) -> User:
    """Owner escape hatch: bypasses ROLE-020..022, including the last admin (ROLE-024)."""
    user = _find(db, _clean_email(email))
    if user is None:
        raise CliError("No user with this email.")
    if user.role != UserRole.ADMIN.value:
        raise CliError("That user is not an admin.")
    if user.is_active and not active:
        user.token_version += 1  # end existing sessions (FR-211)
    user.is_active = active
    db.commit()
    return user


def _bool(value: str) -> bool:
    if value.lower() in {"true", "yes", "1"}:
        return True
    if value.lower() in {"false", "no", "0"}:
        return False
    raise argparse.ArgumentTypeError("use true or false")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("create-first-admin", "create-admin"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--name")
        cmd.add_argument("--email")
    cmd = sub.add_parser("set-admin-active")
    cmd.add_argument("--email", required=True)
    cmd.add_argument("--active", type=_bool, required=True)
    return parser


def main(argv: list[str] | None = None, *, db: Session | None = None) -> int:
    args = build_parser().parse_args(argv)
    own_session = db is None
    if db is None:
        from app.db.session import SessionLocal

        db = SessionLocal()
    try:
        if args.command == "set-admin-active":
            user = set_admin_active(db, args.email, args.active)
            print(f"Admin {user.email} is now {'active' if user.is_active else 'inactive'}.")
        else:
            password = settings.ADMIN_PASSWORD
            if not password and sys.stdin.isatty():
                password = getpass.getpass("Password: ")
            create = create_first_admin if args.command == "create-first-admin" else create_admin
            user = create(db, args.name or settings.ADMIN_NAME, args.email or settings.ADMIN_EMAIL, password)
            print(f"Created admin {user.email}.")
        return 0
    except CliError as exc:
        db.rollback()
        print(f"Error: {exc}", file=sys.stderr)
        return exc.code
    finally:
        if own_session:
            db.close()


if __name__ == "__main__":
    sys.exit(main())
