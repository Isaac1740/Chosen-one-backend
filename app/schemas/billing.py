import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints, field_validator

# Money: exact Decimal, at most 12 digits with 2 decimals (matches numeric(12,2)); serialised as
# a plain decimal string such as "1000.00" (API-003, OQ-34). Never a float.
Money = Annotated[Decimal, Field(max_digits=12, decimal_places=2, allow_inf_nan=False)]
MoneyOut = Annotated[Decimal, PlainSerializer(lambda d: f"{d:.2f}", return_type=str, when_used="json")]

ClientName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
PaymentStatus = Literal["unpaid", "partially_paid", "paid"]


def _clean_contact(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if len(value) > 2000:
        raise ValueError("Contact details must be at most 2000 characters.")
    return value or None


def _clean_notes(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if len(value) > 5000:
        raise ValueError("Notes must be at most 5000 characters.")
    return value or None


class ClientCreate(BaseModel):
    """Clients are always created active; deactivate through PATCH."""

    model_config = ConfigDict(extra="forbid")
    name: ClientName
    contact_details: str | None = None
    _contact = field_validator("contact_details")(_clean_contact)


class ClientUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: ClientName | None = None
    contact_details: str | None = None
    is_active: bool | None = None
    _contact = field_validator("contact_details")(_clean_contact)


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    contact_details: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class BillingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: uuid.UUID
    billing_month: date
    expected_amount: Money
    received_amount: Money = Decimal("0")
    notes: str | None = None
    _notes = field_validator("notes")(_clean_notes)


class BillingUpdate(BaseModel):
    """client_id and billing_month are immutable; sending them is a 422."""

    model_config = ConfigDict(extra="forbid")
    expected_amount: Money | None = None
    received_amount: Money | None = None
    notes: str | None = None
    _notes = field_validator("notes")(_clean_notes)


class BillingOut(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    billing_month: date
    expected_amount: MoneyOut
    received_amount: MoneyOut
    pending_amount: MoneyOut
    payment_status: PaymentStatus
    notes: str | None
    created_at: datetime
    updated_at: datetime


class BillingMonthRow(BaseModel):
    client_id: uuid.UUID
    client_name: str
    client_is_active: bool
    billing: BillingOut | None  # null = "no record" (OQ-35)
