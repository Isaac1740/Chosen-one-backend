"""clients unique lower name

Revision ID: 729e6fc901d9
Revises: ddc8ec8f4815
Create Date: 2026-12-25 00:35:31.813871

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '729e6fc901d9'
down_revision: Union[str, Sequence[str], None] = 'ddc8ec8f4815'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    # DB-021, FR-283: client names unique case-insensitively.
    op.create_index("uq_clients_name_lower", "clients", [sa.text("lower(name)")], unique=True)


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_index("uq_clients_name_lower", table_name="clients")
