"""food_fork_unique_ignore_deleted

FoodItem 刪除一律改為軟刪除（L-069）；uq_food_fork 需排除已刪除列，
否則使用者刪除 Fork 後無法再次 Fork 同一個公版食物（與 uq_exercise_fork_active 一致）。

Revision ID: b7d2f4a91c05
Revises: e4a7c1d93b62
Create Date: 2026-09-30 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d2f4a91c05"
down_revision: str | Sequence[str] | None = "e4a7c1d93b62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_index("uq_food_fork", table_name="food_items", postgresql_where=sa.text("parent_id IS NOT NULL"))
    op.create_index(
        "uq_food_fork",
        "food_items",
        ["creator_id", "parent_id"],
        unique=True,
        postgresql_where=sa.text("parent_id IS NOT NULL AND deleted_at IS NULL"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "uq_food_fork",
        table_name="food_items",
        postgresql_where=sa.text("parent_id IS NOT NULL AND deleted_at IS NULL"),
    )
    op.create_index(
        "uq_food_fork",
        "food_items",
        ["creator_id", "parent_id"],
        unique=True,
        postgresql_where=sa.text("parent_id IS NOT NULL"),
    )
