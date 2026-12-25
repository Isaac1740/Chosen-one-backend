"""Test harness (NFR-092): a real PostgreSQL test database, schema built by Alembic migrations.

The app is pointed at the test database BEFORE any app module is imported. The database name
must end in `_test`; anything else aborts the run so the dev database is never wiped.
"""

import os
from contextlib import nullcontext
from pathlib import Path

import pytest

TEST_DB_NAME = os.environ.get("TEST_DB_NAME", "chosen_one_test")
if not TEST_DB_NAME.endswith("_test"):
    pytest.exit(f"Refusing to run: TEST_DB_NAME '{TEST_DB_NAME}' must end in '_test'.", returncode=2)

os.environ["DB_NAME"] = TEST_DB_NAME
os.environ["ENVIRONMENT"] = "test"
os.environ.setdefault("JWT_SECRET_KEY", "test-only-secret-key-0123456789abcdef-test-only")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.rate_limit import reset_login_limiter  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import engine, get_db, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import User  # noqa: E402

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


def alembic_config() -> Config:
    return Config(str(ALEMBIC_INI))


def reset_schema() -> None:
    """Drop everything in the test database (including alembic_version)."""
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Build the schema once per session from an empty database, via migrations."""
    assert engine.url.database == TEST_DB_NAME
    reset_schema()
    command.upgrade(alembic_config(), "head")
    yield
    engine.dispose()


@pytest.fixture()
def db(migrated_database):
    """A session whose work is rolled back after each test (savepoints allow IntegrityError tests)."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def client(db):
    """FastAPI TestClient (sync) using the per-test session."""

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    # WebSockets open their own short sessions; give them the same rolled-back one.
    app.dependency_overrides[get_session_factory] = lambda: lambda: nullcontext(db)
    # https base URL so the Secure auth cookies are kept in the client's cookie jar.
    with TestClient(app, base_url="https://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


TEST_PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def _fresh_rate_limiter():
    reset_login_limiter()
    yield
    reset_login_limiter()


@pytest.fixture()
def csrf() -> dict[str, str]:
    """Headers every unsafe request needs (SEC-051)."""
    return {"X-CSRF-Intent": "1", "Origin": settings.cors_origins[0]}


@pytest.fixture()
def make_user(db):
    def _make(email="emp@example.com", *, role="employee", password=TEST_PASSWORD, active=True, name="Test User"):
        user = User(
            name=name,
            email=email,
            role=role,
            is_active=active,
            password_hash=hash_password(password) if password else None,
            invitation_token_hash=None if password else "pending-hash",
        )
        db.add(user)
        db.commit()
        return user

    return _make


@pytest.fixture()
def make_client(db):
    from app.models.client import Client

    def _make(name="Acme", *, active=True):
        row = Client(name=name, is_active=active)
        db.add(row)
        db.commit()
        return row

    return _make


@pytest.fixture()
def make_task(db):
    from datetime import UTC, date, datetime

    from app.models.task import Task

    def _make(*, client, assignee, creator, title="Task", due=None, status="script_writing",
              notes=None, deleted=False):
        now = datetime.now(UTC)
        task = Task(
            title=title, client_id=client.id, assigned_to=assignee.id, created_by=creator.id,
            due_date=due or date(2026, 6, 15), status=status, notes=notes,
            submitted_at=now if status == "submitted" else None,
            completed_at=now if status in ("done", "submitted") else None,
            deleted_at=now if deleted else None,
        )
        db.add(task)
        db.commit()
        return task

    return _make


@pytest.fixture()
def client_for(csrf, client):  # `client` installs the get_db override
    """Log a user in with a fresh TestClient (so several users can act in one test)."""
    clients = []

    def _login(email, password=TEST_PASSWORD):
        c = TestClient(app, base_url="https://testserver")
        c.__enter__()
        clients.append(c)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": password}, headers=csrf)
        assert r.status_code == 200, r.text
        return c

    yield _login
    for c in clients:
        c.__exit__(None, None, None)
