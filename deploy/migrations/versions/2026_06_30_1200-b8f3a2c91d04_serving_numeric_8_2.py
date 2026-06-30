"""serving_numeric_8_2

Revision ID: b8f3a2c91d04
Revises: 20c7421727ce
Create Date: 2026-06-30 12:00:00.000000

份數欄位 Numeric(8,3) → Numeric(8,2)；既有列 round 至 2 位小數。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8f3a2c91d04"
down_revision: str | Sequence[str] | None = "20c7421727ce"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        "diet_logs",
        "serving_count",
        existing_type=sa.Numeric(8, 3),
        type_=sa.Numeric(8, 2),
        existing_nullable=False,
        server_default="1.00",
        postgresql_using="round(serving_count, 2)",
    )
    op.alter_column(
        "food_items",
        "serving_amount",
        existing_type=sa.Numeric(8, 3),
        type_=sa.Numeric(8, 2),
        existing_nullable=False,
        server_default="1.00",
        postgresql_using="round(serving_amount, 2)",
    )
    op.alter_column(
        "food_items",
        "total_servings",
        existing_type=sa.Numeric(8, 3),
        type_=sa.Numeric(8, 2),
        existing_nullable=False,
        server_default="1.00",
        postgresql_using="round(total_servings, 2)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        "food_items",
        "total_servings",
        existing_type=sa.Numeric(8, 2),
        type_=sa.Numeric(8, 3),
        existing_nullable=False,
        server_default="1.000",
        postgresql_using="total_servings::numeric(8,3)",
    )
    op.alter_column(
        "food_items",
        "serving_amount",
        existing_type=sa.Numeric(8, 2),
        type_=sa.Numeric(8, 3),
        existing_nullable=False,
        server_default="1.000",
        postgresql_using="serving_amount::numeric(8,3)",
    )
    op.alter_column(
        "diet_logs",
        "serving_count",
        existing_type=sa.Numeric(8, 2),
        type_=sa.Numeric(8, 3),
        existing_nullable=False,
        server_default="1.000",
        postgresql_using="serving_count::numeric(8,3)",
    )
