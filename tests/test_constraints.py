"""DB-070: constraints are enforced by the database itself, not only by application code."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import ChatMessage, Client, MonthlyBilling, Task, TaskHistory, User

FIRST_OF_MONTH = date(2026, 12, 1)


def violates(db, constraint: str, *objects):
    """Assert that flushing `objects` fails on the named constraint/index."""
    with pytest.raises(IntegrityError) as excinfo:
        with db.begin_nested():
            db.add_all(objects)
            db.flush()
    assert constraint in str(excinfo.value)


def make_user(db, email="employee@example.com", **overrides) -> User:
    user = User(name="Test User", email=email, password_hash="hash", role="employee", **overrides)
    db.add(user)
    db.flush()
    return user


def make_client(db, name="Acme") -> Client:
    client = Client(name=name)
    db.add(client)
    db.flush()
    return client


def make_task(db, client, assignee, **overrides) -> Task:
    values = dict(
        client_id=client.id,
        title="Launch film",
        assigned_to=assignee.id,
        due_date=date(2026, 12, 30),
        created_by=assignee.id,
    )
    task = Task(**{**values, **overrides})
    db.add(task)
    db.flush()
    return task


# ---- users ----

def test_email_is_unique_case_insensitively(db):
    make_user(db, "Person@Example.com")
    violates(db, "uq_users_email_lower", User(name="Dup", email="person@example.COM", password_hash="h", role="employee"))


def test_pending_invitation_check(db):
    # Active, no password, no invitation token: unusable account, rejected (DB-012).
    violates(db, "ck_users_pending_has_invitation", User(name="Ghost", email="ghost@example.com", role="employee"))
    # With an invitation token it is a valid pending account.
    pending = User(
        name="Pending", email="pending@example.com", role="employee", invitation_token_hash="abc",
        invitation_expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    db.add(pending)
    db.flush()
    assert pending.password_hash is None


def test_role_must_be_admin_or_employee(db):
    violates(db, "ck_users_role", User(name="X", email="x@example.com", password_hash="h", role="superuser"))


def test_database_defaults_apply_outside_the_orm(db):
    db.execute(text(
        "INSERT INTO users (id, name, email, password_hash, role) "
        "VALUES (gen_random_uuid(), 'Raw', 'raw@example.com', 'h', 'employee')"
    ))
    row = db.execute(text("SELECT is_active, token_version FROM users WHERE email = 'raw@example.com'")).one()
    assert row.is_active is True
    assert row.token_version == 0


# ---- clients ----

def test_client_name_is_unique_case_insensitively(db):
    make_client(db, "Northstar Studio")
    violates(db, "uq_clients_name_lower", Client(name="NORTHSTAR studio"))


# ---- tasks ----

def test_submitted_status_and_submitted_at_move_together(db):
    user, client = make_user(db), make_client(db)
    base = dict(client_id=client.id, title="T", assigned_to=user.id, due_date=date(2026, 12, 30), created_by=user.id)
    violates(db, "ck_tasks_submitted_consistent", Task(status="submitted", **base))
    violates(db, "ck_tasks_submitted_consistent", Task(status="editing", submitted_at=datetime.now(timezone.utc), **base))
    ok = Task(status="submitted", submitted_at=datetime.now(timezone.utc), **base)
    db.add(ok)
    db.flush()


def test_task_status_must_be_valid(db):
    user, client = make_user(db), make_client(db)
    violates(db, "ck_tasks_status", Task(
        client_id=client.id, title="T", assigned_to=user.id, due_date=date(2026, 12, 30),
        created_by=user.id, status="archived",
    ))


def test_task_requires_client_assignee_and_due_date(db):
    user, client = make_user(db), make_client(db)
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(Task(client_id=client.id, title="T", assigned_to=user.id, created_by=user.id))  # no due_date
            db.flush()


# ---- monthly_billing ----

def test_billing_month_must_be_first_day(db):
    client = make_client(db)
    violates(db, "ck_monthly_billing_month_first_day", MonthlyBilling(
        client_id=client.id, billing_month=date(2026, 12, 15), expected_amount=Decimal("100.00")))


@pytest.mark.parametrize("amount", [Decimal("0"), Decimal("-5.00")])
def test_expected_amount_must_be_positive(db, amount):
    client = make_client(db)
    violates(db, "ck_monthly_billing_expected_positive", MonthlyBilling(
        client_id=client.id, billing_month=FIRST_OF_MONTH, expected_amount=amount))


def test_one_billing_record_per_client_per_month(db):
    client = make_client(db)
    db.add(MonthlyBilling(client_id=client.id, billing_month=FIRST_OF_MONTH, expected_amount=Decimal("100")))
    db.flush()
    violates(db, "uq_monthly_billing_client_month", MonthlyBilling(
        client_id=client.id, billing_month=FIRST_OF_MONTH, expected_amount=Decimal("200")))


# ---- foreign keys: ON DELETE RESTRICT ----

def delete_fails(db, obj, constraint: str):
    with pytest.raises(IntegrityError) as excinfo:
        with db.begin_nested():
            db.delete(obj)
            db.flush()
    assert constraint in str(excinfo.value)


def test_cannot_delete_user_or_client_referenced_by_a_task(db):
    user, client = make_user(db), make_client(db)
    make_task(db, client, user)
    delete_fails(db, user, "fk_tasks_")
    delete_fails(db, client, "fk_tasks_client_id_clients")


def test_cannot_delete_user_with_chat_messages(db):
    user = make_user(db)
    db.add(ChatMessage(sender_id=user.id, message="hello"))
    db.flush()
    delete_fails(db, user, "fk_chat_messages_sender_id_users")


def test_cannot_delete_task_with_history(db):
    user, client = make_user(db), make_client(db)
    task = make_task(db, client, user)
    db.add(TaskHistory(task_id=task.id, changed_by=user.id, event_type="created", new_status="script_writing"))
    db.flush()
    delete_fails(db, task, "fk_task_history_task_id_tasks")


def test_cannot_delete_client_with_billing(db):
    client = make_client(db)
    db.add(MonthlyBilling(client_id=client.id, billing_month=FIRST_OF_MONTH, expected_amount=Decimal("100")))
    db.flush()
    delete_fails(db, client, "fk_monthly_billing_client_id_clients")


# ---- task_history / chat_messages checks ----

def test_history_event_and_status_values_are_checked(db):
    user, client = make_user(db), make_client(db)
    task = make_task(db, client, user)
    violates(db, "ck_task_history_event_type", TaskHistory(task_id=task.id, changed_by=user.id, event_type="exploded"))
    violates(db, "ck_task_history_new_status", TaskHistory(
        task_id=task.id, changed_by=user.id, event_type="status_changed", new_status="archived"))


def test_chat_message_must_not_be_blank_or_too_long(db):
    user = make_user(db)
    violates(db, "ck_chat_messages_not_blank", ChatMessage(sender_id=user.id, message="   "))
    violates(db, "ck_chat_messages_max_length", ChatMessage(sender_id=user.id, message="x" * 2001))
