"""users invitation and constraints

Revision ID: ddc8ec8f4815
Revises: 83c8f260cebe
Create Date: 2026-12-25 00:35:30.791031

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ddc8ec8f4815'
down_revision: Union[str, Sequence[str], None] = '83c8f260cebe'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    # Pending invitations have no password yet (C-02, DB-013).
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=True)
    # DB-level defaults so rows inserted outside the ORM are valid (C-08).
    op.alter_column(
        "users", "is_active", existing_type=sa.Boolean(), existing_nullable=False,
        server_default=sa.text("true"),
    )
    op.alter_column(
        "users", "token_version", existing_type=sa.Integer(), existing_nullable=False,
        server_default=sa.text("0"),
    )
    # Case-insensitive unique email (C-09, OQ-26).
    op.drop_index("ix_users_email", table_name="users")
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)
    # Invitation lookup by hash (C-10, DB-010) and active-admin counts (DB-011).
    op.create_index(
        "ix_users_invitation_token_hash", "users", ["invitation_token_hash"],
        postgresql_where=sa.text("invitation_token_hash IS NOT NULL"),
    )
    op.create_index("ix_users_role_is_active", "users", ["role", "is_active"])
    # DB-012: an active account with no password must carry an invitation token.
    op.create_check_constraint(
        "ck_users_pending_has_invitation", "users",
        "NOT (is_active AND password_hash IS NULL) OR invitation_token_hash IS NOT NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_constraint("ck_users_pending_has_invitation", "users", type_="check")
    op.drop_index("ix_users_role_is_active", table_name="users")
    op.drop_index("ix_users_invitation_token_hash", table_name="users")
    op.drop_index("uq_users_email_lower", table_name="users")
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.alter_column("users", "token_version", existing_type=sa.Integer(), existing_nullable=False, server_default=None)
    op.alter_column("users", "is_active", existing_type=sa.Boolean(), existing_nullable=False, server_default=None)
    # Fails if pending users (NULL password_hash) still exist; remove or complete them first.
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=False)
