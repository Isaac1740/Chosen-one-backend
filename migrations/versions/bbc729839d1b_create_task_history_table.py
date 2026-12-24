"""create task history table

Revision ID: bbc729839d1b
Revises: 9dc02ddb81f0
Create Date: 2026-12-25 00:35:34.620162

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'bbc729839d1b'
down_revision: Union[str, Sequence[str], None] = '9dc02ddb81f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "task_history",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("changed_by", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("old_status", sa.String(length=20), nullable=True),
        sa.Column("new_status", sa.String(length=20), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name="fk_task_history_task_id_tasks", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["changed_by"], ["users.id"], name="fk_task_history_changed_by_users", ondelete="RESTRICT"),
        sa.CheckConstraint(
            "event_type IN ('created', 'status_changed', 'submitted', 'reassigned', 'edited', 'deleted', 'restored')",
            name="ck_task_history_event_type",
        ),
        sa.CheckConstraint(
            "old_status IS NULL OR old_status IN ('script_writing', 'shooting', 'editing', 'done', 'submitted')",
            name="ck_task_history_old_status",
        ),
        sa.CheckConstraint(
            "new_status IS NULL OR new_status IN ('script_writing', 'shooting', 'editing', 'done', 'submitted')",
            name="ck_task_history_new_status",
        ),
    )
    op.create_index("ix_task_history_task_id_changed_at", "task_history", ["task_id", "changed_at"])


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_table("task_history")
