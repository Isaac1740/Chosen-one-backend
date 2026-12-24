import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Numeric, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.timestamped import Timestamped


class MonthlyBilling(Timestamped, Base):
    __tablename__ = "monthly_billing"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("clients.id", name="fk_monthly_billing_client_id_clients", ondelete="RESTRICT"),
        nullable=False,
    )

    # First day of the month (FR-274).
    billing_month: Mapped[date] = mapped_column(Date, nullable=False)

    expected_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    received_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0"),
        server_default=text("0"),
    )

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "EXTRACT(day FROM billing_month) = 1", name="ck_monthly_billing_month_first_day"
        ),
        CheckConstraint("expected_amount > 0", name="ck_monthly_billing_expected_positive"),
        CheckConstraint("received_amount >= 0", name="ck_monthly_billing_received_non_negative"),
        UniqueConstraint("client_id", "billing_month", name="uq_monthly_billing_client_month"),
        Index("ix_monthly_billing_billing_month", "billing_month"),
    )
