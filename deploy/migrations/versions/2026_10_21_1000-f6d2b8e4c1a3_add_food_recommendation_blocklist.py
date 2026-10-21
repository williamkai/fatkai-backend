"""add_food_recommendation_blocklist

新增推薦黑名單 food_recommendation_blocklist：使用者個人的推薦排除清單，
(user_id, food_item_id) 唯一，使用者或食物刪除時連帶清除。

Revision ID: f6d2b8e4c1a3
Revises: e5c1a9d3b7f2
Create Date: 2026-10-21 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f6d2b8e4c1a3"
down_revision: str | Sequence[str] | None = "e5c1a9d3b7f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "food_recommendation_blocklist"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="使用者ID"),
        sa.Column("food_item_id", sa.Integer(), nullable=False, comment="被排除的食物ID"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="建立時間 (UTC)",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="最後更新時間 (UTC)",
        ),
        sa.ForeignKeyConstraint(["food_item_id"], ["food_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        comment="食物推薦黑名單：使用者個人的推薦排除清單，只影響推薦",
    )
    op.create_index(op.f(f"ix_{_TABLE}_created_at"), _TABLE, ["created_at"], unique=False)
    op.create_index(op.f(f"ix_{_TABLE}_food_item_id"), _TABLE, ["food_item_id"], unique=False)
    op.create_index(op.f(f"ix_{_TABLE}_user_id"), _TABLE, ["user_id"], unique=False)
    op.create_index("uq_recommendation_blocklist_user_food", _TABLE, ["user_id", "food_item_id"], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("uq_recommendation_blocklist_user_food", table_name=_TABLE)
    op.drop_index(op.f(f"ix_{_TABLE}_user_id"), table_name=_TABLE)
    op.drop_index(op.f(f"ix_{_TABLE}_food_item_id"), table_name=_TABLE)
    op.drop_index(op.f(f"ix_{_TABLE}_created_at"), table_name=_TABLE)
    op.drop_table(_TABLE)
