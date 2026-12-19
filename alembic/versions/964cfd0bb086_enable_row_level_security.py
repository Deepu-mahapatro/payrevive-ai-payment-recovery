"""enable row level security

Revision ID: 964cfd0bb086
Revises: 8ecd98c38209
Create Date: 2026-12-02 23:17:42.700282

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '964cfd0bb086'
down_revision: Union[str, Sequence[str], None] = '8ecd98c38209'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Protects application tables from direct public access."""

    tables = (
        "orders",
        "payments",
        "webhook_events",
        "alembic_version",
    )

    for table in tables:
        op.execute(
            f"ALTER TABLE public.{table} "
            "ENABLE ROW LEVEL SECURITY"
        )

        op.execute(
            f"REVOKE ALL PRIVILEGES ON TABLE public.{table} "
            "FROM PUBLIC, anon, authenticated"
        )


def downgrade() -> None:
    """Prevents accidental removal of database security."""

    raise RuntimeError(
        "Security migration cannot be automatically reversed."
    )
