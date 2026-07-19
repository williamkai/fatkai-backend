"""restrict_catalog_parent_lineage

Revision ID: ae9171efa913
Revises: 97cf2ef104bc
Create Date: 2026-07-19 17:13:47.545615
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ae9171efa913"
down_revision: str | Sequence[str] | None = "97cf2ef104bc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """禁止 hard delete 已被 Private Fork 引用的 Public catalog source。"""
    op.drop_constraint(
        op.f("exercises_parent_id_fkey"),
        "exercises",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("exercises_parent_id_fkey"),
        "exercises",
        "exercises",
        ["parent_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        op.f("food_items_parent_id_fkey"),
        "food_items",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("food_items_parent_id_fkey"),
        "food_items",
        "food_items",
        ["parent_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    """還原為刪除 source 時自動清除 Fork lineage。"""
    op.drop_constraint(
        op.f("food_items_parent_id_fkey"),
        "food_items",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("food_items_parent_id_fkey"),
        "food_items",
        "food_items",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.drop_constraint(
        op.f("exercises_parent_id_fkey"),
        "exercises",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("exercises_parent_id_fkey"),
        "exercises",
        "exercises",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )
