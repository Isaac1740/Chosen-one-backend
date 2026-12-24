"""create monthly billing table

Revision ID: 9dc02ddb81f0
Revises: 6cc01dd1693b
Create Date: 2026-12-25 00:35:33.759838

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9dc02ddb81f0'
down_revision: Union[str, Sequence[str], None] = '6cc01dd1693b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "monthly_billing",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("billing_month", sa.Date(), nullable=False),
        sa.Column("expected_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("received_amount", sa.Numeric(precision=12, scale=2), server_default=sa.text("0"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], name="fk_monthly_billing_client_id_clients", ondelete="RESTRICT"),
        sa.CheckConstraint("EXTRACT(day FROM billing_month) = 1", name="ck_monthly_billing_month_first_day"),
        sa.CheckConstraint("expected_amount > 0", name="ck_monthly_billing_expected_positive"),
        sa.CheckConstraint("received_amount >= 0", name="ck_monthly_billing_received_non_negative"),
        sa.UniqueConstraint("client_id", "billing_month", name="uq_monthly_billing_client_month"),
    )
    op.create_index("ix_monthly_billing_billing_month", "monthly_billing", ["billing_month"])


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_table("monthly_billing")
