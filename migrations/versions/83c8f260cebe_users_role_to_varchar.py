"""users role to varchar

Revision ID: 83c8f260cebe
Revises: ee485d8cfad4
Create Date: 2026-12-25 00:35:29.973523

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '83c8f260cebe'
down_revision: Union[str, Sequence[str], None] = 'ee485d8cfad4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    # Native enum -> varchar + CHECK (D-10, OQ-50, C-07).
    op.execute("ALTER TABLE users ALTER COLUMN role TYPE varchar(20) USING role::text")
    op.execute("DROP TYPE user_role")
    op.create_check_constraint("ck_users_role", "users", "role IN ('admin', 'employee')")


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_constraint("ck_users_role", "users", type_="check")
    op.execute("CREATE TYPE user_role AS ENUM ('admin', 'employee')")
    op.execute("ALTER TABLE users ALTER COLUMN role TYPE user_role USING role::user_role")
