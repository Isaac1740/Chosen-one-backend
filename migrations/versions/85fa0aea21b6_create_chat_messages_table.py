"""create chat messages table

Revision ID: 85fa0aea21b6
Revises: bbc729839d1b
Create Date: 2026-12-25 00:35:35.501423

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '85fa0aea21b6'
down_revision: Union[str, Sequence[str], None] = 'bbc729839d1b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("sender_id", sa.UUID(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["sender_id"], ["users.id"], name="fk_chat_messages_sender_id_users", ondelete="RESTRICT"),
        sa.CheckConstraint("char_length(btrim(message)) > 0", name="ck_chat_messages_not_blank"),
        sa.CheckConstraint("char_length(message) <= 2000", name="ck_chat_messages_max_length"),
    )
    # DB-060: history ordered by (created_at, id).
    op.create_index(
        "ix_chat_messages_created_at_id", "chat_messages",
        [sa.text("created_at DESC"), sa.text("id DESC")],
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_table("chat_messages")
