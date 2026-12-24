"""create tasks table

Revision ID: 6cc01dd1693b
Revises: 729e6fc901d9
Create Date: 2026-12-25 00:35:32.846576

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6cc01dd1693b'
down_revision: Union[str, Sequence[str], None] = '729e6fc901d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "tasks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("assigned_to", sa.UUID(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="script_writing", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], name="fk_tasks_client_id_clients", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["assigned_to"], ["users.id"], name="fk_tasks_assigned_to_users", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name="fk_tasks_created_by_users", ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('script_writing', 'shooting', 'editing', 'done', 'submitted')",
            name="ck_tasks_status",
        ),
        sa.CheckConstraint("char_length(btrim(title)) > 0", name="ck_tasks_title_not_blank"),
        sa.CheckConstraint(
            "(status = 'submitted') = (submitted_at IS NOT NULL)",
            name="ck_tasks_submitted_consistent",
        ),
    )
    # DB-031: partial indexes for dashboards and the Submitted page.
    op.create_index(
        "ix_tasks_assigned_to_due_date_open", "tasks", ["assigned_to", "due_date"],
        postgresql_where=sa.text("deleted_at IS NULL AND status <> 'submitted'"),
    )
    op.create_index(
        "ix_tasks_due_date_open", "tasks", ["due_date"],
        postgresql_where=sa.text("deleted_at IS NULL AND status <> 'submitted'"),
    )
    op.create_index(
        "ix_tasks_assigned_to_submitted_at", "tasks", ["assigned_to", sa.text("submitted_at DESC")],
        postgresql_where=sa.text("status = 'submitted' AND deleted_at IS NULL"),
    )
    op.create_index("ix_tasks_client_id", "tasks", ["client_id"])


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_table("tasks")
