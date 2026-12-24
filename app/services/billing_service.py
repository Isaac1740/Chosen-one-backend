"""Monthly billing (FR-272..282, FR-284, OQ-32..38). Records are edited, never deleted."""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import not_found, permission_denied
from app.core.errors import AppError, validation_error
from app.models.client import Client
from app.models.enums import UserRole
from app.models.monthly_billing import MonthlyBilling
from app.models.user import User

ZERO = Decimal("0")


def _require_admin(actor: User) -> None:
    if actor.role != UserRole.ADMIN.value:
        raise permission_denied()


def compute_pending(expected: Decimal, received: Decimal) -> Decimal:
    """max(0, expected - received) (FR-275). Overpayment shows 0 (FR-282)."""
    return max(ZERO, expected - received)


def compute_status(expected: Decimal, received: Decimal) -> str:
    """expected > 0 is guaranteed by validation, so the rules never overlap (FR-276)."""
    if received <= ZERO:
        return "unpaid"
    if received < expected:
        return "partially_paid"
    return "paid"


def _check_month(value: date, field: str) -> date:
    if value.day != 1:
        raise validation_error(field, "Must be the first day of a month (YYYY-MM-01).")
    return value


def _check_amount(value: Decimal, field: str, *, positive: bool) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise validation_error(field, "Must be a decimal amount.")
    if value.as_tuple().exponent < -2:
        raise validation_error(field, "At most 2 decimal places.")
    if positive and value <= ZERO:
        raise validation_error(field, "Must be greater than 0.")
    if not positive and value < ZERO:
        raise validation_error(field, "Must not be negative.")
    return value


def _duplicate() -> AppError:
    return AppError(409, "billing_duplicate", "A billing record for this client and month already exists.")


def get_by_id(db: Session, actor: User, billing_id: uuid.UUID) -> MonthlyBilling:
    _require_admin(actor)
    record = db.get(MonthlyBilling, billing_id)
    if record is None:
        raise not_found("Billing record")
    return record


def create(
    db: Session,
    actor: User,
    client_id: uuid.UUID,
    billing_month: date,
    expected_amount: Decimal,
    received_amount: Decimal = ZERO,
    notes: str | None = None,
) -> MonthlyBilling:
    _require_admin(actor)
    _check_month(billing_month, "billing_month")
    _check_amount(expected_amount, "expected_amount", positive=True)
    _check_amount(received_amount, "received_amount", positive=False)
    if db.get(Client, client_id) is None:  # an inactive client is fine (OQ-37)
        raise validation_error("client_id", "Client does not exist.")
    if db.scalar(
        select(MonthlyBilling.id).where(
            MonthlyBilling.client_id == client_id, MonthlyBilling.billing_month == billing_month
        )
    ):
        raise _duplicate()
    record = MonthlyBilling(
        client_id=client_id, billing_month=billing_month, expected_amount=expected_amount,
        received_amount=received_amount, notes=notes,
    )
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _duplicate() from None
    return record


def update(db: Session, actor: User, billing_id: uuid.UUID, fields: dict) -> MonthlyBilling:
    """Amounts and notes only; any month is editable (OQ-38). `fields` holds the keys sent."""
    _require_admin(actor)
    allowed = {"expected_amount", "received_amount", "notes"}
    extra = set(fields) - allowed
    if extra:
        raise validation_error(sorted(extra)[0], "This field cannot be changed.")
    record = db.get(MonthlyBilling, billing_id, with_for_update=True)
    if record is None:
        raise not_found("Billing record")
    for name, positive in (("expected_amount", True), ("received_amount", False)):
        if name in fields:
            if fields[name] is None:
                raise validation_error(name, "This field cannot be empty.")
            setattr(record, name, _check_amount(fields[name], name, positive=positive))
    if "notes" in fields:
        record.notes = fields["notes"]
    db.commit()
    return record


@dataclass
class MonthRow:
    client: Client
    billing: MonthlyBilling | None


def list_month(db: Session, actor: User, month: date) -> list[MonthRow]:
    """All active clients, plus inactive clients that have a record this month (FR-279).
    Ordered by client name, case-insensitive."""
    _require_admin(actor)
    _check_month(month, "month")
    rows = db.execute(
        select(Client, MonthlyBilling)
        .outerjoin(
            MonthlyBilling,
            (MonthlyBilling.client_id == Client.id) & (MonthlyBilling.billing_month == month),
        )
        .where(or_(Client.is_active.is_(True), MonthlyBilling.id.is_not(None)))
        .order_by(func.lower(Client.name), Client.id)
    ).all()
    return [MonthRow(c, b) for c, b in rows]
