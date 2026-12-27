"""create chat reactions table

Revision ID: a1f4c9d27b35
Revises: 85fa0aea21b6
Create Date: 2026-12-27 13:10:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a1f4c9d27b35"
down_revision: Union[str, Sequence[str], None] = "85fa0aea21b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "chat_reactions",
        sa.Column("message_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("emoji", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("message_id", "user_id"),
        sa.ForeignKeyConstraint(["message_id"], ["chat_messages.id"], name="fk_chat_reactions_message_id_chat_messages", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_chat_reactions_user_id_users", ondelete="CASCADE"),
        sa.CheckConstraint("char_length(emoji) BETWEEN 1 AND 8", name="ck_chat_reactions_emoji_length"),
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_table("chat_reactions")
