import pytest
from sqlalchemy import select

from app.cli import main
from app.core.config import settings
from app.models.user import User


@pytest.fixture(autouse=True)
def _admin_password(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "owner-password-123")


def run(db, *args):
    return main(list(args), db=db)


def test_ac071_first_admin_once_only(db, capsys):
    assert run(db, "create-first-admin", "--name", "Owner", "--email", "Owner@Example.com") == 0
    admins = db.scalars(select(User).where(User.role == "admin")).all()
    assert len(admins) == 1
    admin = admins[0]
    assert admin.email == "owner@example.com" and admin.is_active and admin.token_version == 0
    assert admin.password_hash.startswith("$argon2id$") and admin.invitation_token_hash is None
    assert run(db, "create-first-admin", "--name", "Two", "--email", "two@example.com") == 1
    assert len(db.scalars(select(User).where(User.role == "admin")).all()) == 1
    assert "already exists" in capsys.readouterr().err


def test_first_admin_refuses_even_if_existing_admin_inactive(db, make_user):
    make_user("old@example.com", role="admin", active=False)
    assert run(db, "create-first-admin", "--name", "N", "--email", "n@example.com") == 1


def test_create_admin_needs_no_existing_admin_and_validates(db, monkeypatch):
    assert run(db, "create-admin", "--name", "A", "--email", "a@example.com") == 0
    assert run(db, "create-admin", "--name", "B", "--email", "b@example.com") == 0
    assert run(db, "create-admin", "--name", "C", "--email", "not-an-email") == 2
    assert run(db, "create-admin", "--name", "A", "--email", "A@example.com") == 1  # duplicate
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "short")
    assert run(db, "create-admin", "--name", "D", "--email", "d@example.com") == 2


def test_set_admin_active_bypasses_last_admin_rule(db, make_user):
    admin = make_user("a@example.com", role="admin")
    emp = make_user("e@example.com")
    assert run(db, "set-admin-active", "--email", "a@example.com", "--active", "false") == 0
    db.refresh(admin)
    assert admin.is_active is False and admin.token_version == 1
    assert run(db, "set-admin-active", "--email", "a@example.com", "--active", "true") == 0
    db.refresh(admin)
    assert admin.is_active is True
    assert run(db, "set-admin-active", "--email", "e@example.com", "--active", "false") == 1
    db.refresh(emp)
    assert emp.is_active is True
