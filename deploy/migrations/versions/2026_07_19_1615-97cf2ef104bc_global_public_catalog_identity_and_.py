"""global_public_catalog_identity_and_tombstone

Revision ID: 97cf2ef104bc
Revises: 43fa548c42fe
Create Date: 2026-07-19 16:15:33.449836

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "97cf2ef104bc"
down_revision: str | Sequence[str] | None = "43fa548c42fe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """升級Public catalog identity與FoodItem tombstone schema。"""
    op.drop_index(
        op.f("uq_exercise_root_active"),
        table_name="exercises",
        postgresql_where="((parent_id IS NULL) AND (deleted_at IS NULL) AND (creator_id IS NOT NULL))",
    )
    op.create_index(
        "uq_exercise_public_root_active",
        "exercises",
        [sa.literal_column("lower(name)"), sa.literal_column("lower(COALESCE(part, ''))")],
        unique=True,
        postgresql_where=sa.text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
    )
    op.add_column(
        "food_items",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, comment="刪除時間 (NULL 代表未刪除)"),
    )
    op.drop_index(
        op.f("uq_food_root_user"),
        table_name="food_items",
        postgresql_where="((parent_id IS NULL) AND (creator_id IS NOT NULL))",
    )
    op.create_index(op.f("ix_food_items_deleted_at"), "food_items", ["deleted_at"], unique=False)
    op.create_index(
        "uq_food_public_root_active",
        "food_items",
        [sa.literal_column("lower(name)"), sa.literal_column("lower(COALESCE(brand, ''))")],
        unique=True,
        postgresql_where=sa.text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
    )


def downgrade() -> None:
    """在沒有FoodItem tombstone時安全還原舊identity schema。"""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM food_items WHERE deleted_at IS NOT NULL) THEN
                    RAISE EXCEPTION
                        '無法降級：FoodItem tombstone已存在，請改用相符版本的備份還原';
                END IF;
            END
            $$;
            """
        )
    )
    op.drop_index(
        "uq_food_public_root_active",
        table_name="food_items",
        postgresql_where=sa.text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
    )
    op.drop_index(op.f("ix_food_items_deleted_at"), table_name="food_items")
    op.create_index(
        op.f("uq_food_root_user"),
        "food_items",
        ["creator_id", "name", sa.literal_column("COALESCE(brand, ''::character varying)")],
        unique=True,
        postgresql_where="((parent_id IS NULL) AND (creator_id IS NOT NULL))",
    )
    op.drop_column("food_items", "deleted_at")
    op.drop_index(
        "uq_exercise_public_root_active",
        table_name="exercises",
        postgresql_where=sa.text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
    )
    op.create_index(
        op.f("uq_exercise_root_active"),
        "exercises",
        ["creator_id", "name", sa.literal_column("COALESCE(part, ''::character varying)")],
        unique=True,
        postgresql_where="((parent_id IS NULL) AND (deleted_at IS NULL) AND (creator_id IS NOT NULL))",
    )
