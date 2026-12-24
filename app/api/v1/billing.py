"""Billing routes, admin only (FR-270..285). No DELETE: records are edited, not deleted (OQ-37)."""

import uuid
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db.session import get_db
from app.models.monthly_billing import MonthlyBilling
from app.models.user import User
from app.schemas.billing import BillingCreate, BillingMonthRow, BillingOut, BillingUpdate
from app.services import billing_service

router = APIRouter(prefix="/billing", tags=["billing"])


def to_out(record: MonthlyBilling) -> BillingOut:
    """Pending amount and payment status are computed on read, never stored (FR-277)."""
    return BillingOut(
        id=record.id, client_id=record.client_id, billing_month=record.billing_month,
        expected_amount=record.expected_amount, received_amount=record.received_amount,
        pending_amount=billing_service.compute_pending(record.expected_amount, record.received_amount),
        payment_status=billing_service.compute_status(record.expected_amount, record.received_amount),
        notes=record.notes, created_at=record.created_at, updated_at=record.updated_at,
    )


@router.get("", response_model=list[BillingMonthRow])
def month_view(month: date, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [
        BillingMonthRow(
            client_id=r.client.id, client_name=r.client.name, client_is_active=r.client.is_active,
            billing=to_out(r.billing) if r.billing else None,
        )
        for r in billing_service.list_month(db, actor, month)
    ]


@router.post("", response_model=BillingOut, status_code=201)
def create_billing(body: BillingCreate, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    return to_out(billing_service.create(db, actor, **body.model_dump()))


@router.patch("/{billing_id}", response_model=BillingOut)
def update_billing(
    billing_id: uuid.UUID, body: BillingUpdate, actor: User = Depends(require_admin), db: Session = Depends(get_db)
):
    return to_out(billing_service.update(db, actor, billing_id, body.model_dump(exclude_unset=True)))
