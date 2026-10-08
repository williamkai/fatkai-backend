"""add_food_vendor_category

Revision ID: c174a2a75760
Revises: 71eb9421f117
Create Date: 2026-10-08 11:05:29.802060

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c174a2a75760"
down_revision: str | Sequence[str] | None = "71eb9421f117"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "food_categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("code", sa.String(length=30), nullable=False, comment="穩定代碼 (例如 rice_roll)"),
        sa.Column("name", sa.String(length=30), nullable=False, comment="顯示名稱"),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
            comment="是否啟用 (停用後不可再被選用)",
        ),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False, comment="顯示排序 (小到大)"),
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
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, comment="刪除時間 (NULL 代表未刪除)"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
        comment="食物分類：系統自有、與廠商無關的食物種類（飯糰、飲料等），僅 Admin 維護",
    )
    op.create_index(op.f("ix_food_categories_created_at"), "food_categories", ["created_at"], unique=False)
    op.create_index(op.f("ix_food_categories_deleted_at"), "food_categories", ["deleted_at"], unique=False)
    op.create_index(
        "uq_food_category_name_active",
        "food_categories",
        [sa.literal_column("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "food_vendors",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column(
            "code", sa.String(length=30), nullable=False, comment="穩定代碼 (匯入時指定廠商用，例如 family_mart)"
        ),
        sa.Column("name", sa.String(length=50), nullable=False, comment="顯示名稱"),
        sa.Column(
            "channel",
            sa.String(length=30),
            nullable=False,
            comment="通路類型 (convenience_store/supermarket/restaurant/street_food/home_cooked/other)",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
            comment="是否啟用 (停用後不可再被選用)",
        ),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False, comment="顯示排序 (小到大)"),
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
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, comment="刪除時間 (NULL 代表未刪除)"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
        comment="食物廠商：食物的販售通路或來源（全家、7-11、早餐店等），僅 Admin 維護",
    )
    op.create_index(op.f("ix_food_vendors_created_at"), "food_vendors", ["created_at"], unique=False)
    op.create_index(op.f("ix_food_vendors_deleted_at"), "food_vendors", ["deleted_at"], unique=False)
    op.create_index(
        "uq_food_vendor_name_active",
        "food_vendors",
        [sa.literal_column("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "food_vendor_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("food_item_id", sa.Integer(), nullable=False, comment="食物ID"),
        sa.Column("vendor_id", sa.Integer(), nullable=False, comment="廠商ID"),
        sa.Column(
            "vendor_product_code",
            sa.String(length=50),
            nullable=True,
            comment="廠商自己的商品代碼 (例如全家 CMNO)，匯入時判斷身分用",
        ),
        sa.Column(
            "vendor_category_raw", sa.String(length=50), nullable=True, comment="廠商原始分類名稱 (僅保存，不用於篩選)"
        ),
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
        sa.ForeignKeyConstraint(["vendor_id"], ["food_vendors.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        comment="食物與販售廠商的關聯：同一個食物可在多個廠商買得到",
    )
    op.create_index(op.f("ix_food_vendor_items_created_at"), "food_vendor_items", ["created_at"], unique=False)
    op.create_index(op.f("ix_food_vendor_items_food_item_id"), "food_vendor_items", ["food_item_id"], unique=False)
    op.create_index(op.f("ix_food_vendor_items_vendor_id"), "food_vendor_items", ["vendor_id"], unique=False)
    op.create_index(
        "uq_food_vendor_item_code",
        "food_vendor_items",
        ["vendor_id", "vendor_product_code"],
        unique=True,
        postgresql_where=sa.text("vendor_product_code IS NOT NULL"),
    )
    op.create_index("uq_food_vendor_item_food_vendor", "food_vendor_items", ["food_item_id", "vendor_id"], unique=True)
    op.add_column(
        "food_items", sa.Column("category_id", sa.Integer(), nullable=True, comment="食物分類ID (系統自有分類)")
    )
    op.add_column("food_items", sa.Column("manufacturer", sa.String(length=100), nullable=True, comment="製造商名稱"))
    op.add_column(
        "food_items", sa.Column("caffeine", sa.Numeric(precision=10, scale=2), nullable=True, comment="咖啡因 (mg)")
    )
    op.add_column(
        "food_items",
        sa.Column(
            "allergens",
            sa.ARRAY(sa.String(length=30)),
            nullable=True,
            comment="過敏原代碼陣列 (NULL=未知；空陣列=來源標示無過敏原)",
        ),
    )
    op.add_column(
        "food_items",
        sa.Column(
            "external_image_url",
            sa.String(length=500),
            nullable=True,
            comment="外部圖片網址 (廠商託管；無自己上傳的圖片時使用)",
        ),
    )
    op.alter_column(
        "food_items",
        "brand",
        existing_type=sa.VARCHAR(length=50),
        comment="商品品牌 (不是販售通路，通路見 food_vendor_items)",
        existing_comment="品牌名稱",
        existing_nullable=True,
    )
    op.drop_index(op.f("ix_food_items_brand"), table_name="food_items")
    op.create_index("ix_food_item_allergens", "food_items", ["allergens"], unique=False, postgresql_using="gin")
    op.create_index(
        "ix_food_item_public_category",
        "food_items",
        ["category_id"],
        unique=False,
        postgresql_where=sa.text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
    )
    op.create_foreign_key(
        "food_items_category_id_fkey", "food_items", "food_categories", ["category_id"], ["id"], ondelete="RESTRICT"
    )
    _seed_vendors_and_categories()
    _move_channel_brands_to_vendor_items()


def downgrade() -> None:
    """Downgrade schema."""
    _move_vendor_items_back_to_brand()
    op.drop_constraint("food_items_category_id_fkey", "food_items", type_="foreignkey")
    op.drop_index(
        "ix_food_item_public_category",
        table_name="food_items",
        postgresql_where=sa.text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
    )
    op.drop_index("ix_food_item_allergens", table_name="food_items", postgresql_using="gin")
    op.create_index(op.f("ix_food_items_brand"), "food_items", ["brand"], unique=False)
    op.alter_column(
        "food_items",
        "brand",
        existing_type=sa.VARCHAR(length=50),
        comment="品牌名稱",
        existing_comment="商品品牌 (不是販售通路，通路見 food_vendor_items)",
        existing_nullable=True,
    )
    op.drop_column("food_items", "external_image_url")
    op.drop_column("food_items", "allergens")
    op.drop_column("food_items", "caffeine")
    op.drop_column("food_items", "manufacturer")
    op.drop_column("food_items", "category_id")
    op.drop_index("uq_food_vendor_item_food_vendor", table_name="food_vendor_items")
    op.drop_index(
        "uq_food_vendor_item_code",
        table_name="food_vendor_items",
        postgresql_where=sa.text("vendor_product_code IS NOT NULL"),
    )
    op.drop_index(op.f("ix_food_vendor_items_vendor_id"), table_name="food_vendor_items")
    op.drop_index(op.f("ix_food_vendor_items_food_item_id"), table_name="food_vendor_items")
    op.drop_index(op.f("ix_food_vendor_items_created_at"), table_name="food_vendor_items")
    op.drop_table("food_vendor_items")
    op.drop_index(
        "uq_food_vendor_name_active", table_name="food_vendors", postgresql_where=sa.text("deleted_at IS NULL")
    )
    op.drop_index(op.f("ix_food_vendors_deleted_at"), table_name="food_vendors")
    op.drop_index(op.f("ix_food_vendors_created_at"), table_name="food_vendors")
    op.drop_table("food_vendors")
    op.drop_index(
        "uq_food_category_name_active", table_name="food_categories", postgresql_where=sa.text("deleted_at IS NULL")
    )
    op.drop_index(op.f("ix_food_categories_deleted_at"), table_name="food_categories")
    op.drop_index(op.f("ix_food_categories_created_at"), table_name="food_categories")
    op.drop_table("food_categories")


# (code, 顯示名稱, channel)；名稱與舊 food_items.brand 的通路式用法對應
_VENDORS: list[tuple[str, str, str]] = [
    ("family_mart", "全家", "convenience_store"),
    ("seven_eleven", "7-11", "convenience_store"),
    ("hi_life", "萊爾富", "convenience_store"),
    ("ok_mart", "OK超商", "convenience_store"),
    ("pxmart", "全聯", "supermarket"),
    ("costco", "Costco", "supermarket"),
    ("mcdonalds", "麥當勞", "restaurant"),
    ("sihai_youlong", "四海遊龍", "restaurant"),
]

# (code, 顯示名稱)；與 scripts/build_family_import.py 的 CATEGORY_MAP 一致
_CATEGORIES: list[tuple[str, str]] = [
    ("main_meal", "主餐麵飯"),
    ("rice_roll", "飯糰壽司"),
    ("bread_sandwich", "麵包三明治"),
    ("beverage", "飲料"),
    ("dairy", "乳製品"),
    ("dessert", "冰品甜點"),
    ("snack", "點心零食"),
    ("side_dish", "小菜滷味湯品"),
    ("hot_food", "熱食"),
    ("frozen_food", "冷凍食品"),
    ("supplement", "營養食品"),
    ("fresh_salad", "生鮮蔬果沙拉"),
    ("egg", "蛋品"),
    ("processed_food", "加工食品"),
]


def _seed_vendors_and_categories() -> None:
    """建立初始廠商與分類，讓既有資料與日後匯入有對象可以關聯。"""
    vendors = sa.table(
        "food_vendors",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("channel", sa.String),
        sa.column("sort_order", sa.Integer),
    )
    categories = sa.table(
        "food_categories",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("sort_order", sa.Integer),
    )
    op.bulk_insert(
        vendors,
        [{"code": c, "name": n, "channel": ch, "sort_order": i * 10} for i, (c, n, ch) in enumerate(_VENDORS)],
    )
    op.bulk_insert(categories, [{"code": c, "name": n, "sort_order": i * 10} for i, (c, n) in enumerate(_CATEGORIES)])


def _move_channel_brands_to_vendor_items() -> None:
    """舊 brand 中的通路（全家等）改成廠商關聯並清空 brand；Fork 一併處理，與建立 Fork 時複製關聯的規則一致。"""
    op.execute(
        """
        INSERT INTO food_vendor_items (food_item_id, vendor_id)
        SELECT f.id, v.id
        FROM food_items AS f
        JOIN food_vendors AS v ON lower(f.brand) = lower(v.name)
        WHERE f.brand IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE food_items AS f
        SET brand = NULL
        FROM food_vendors AS v
        WHERE f.brand IS NOT NULL AND lower(f.brand) = lower(v.name)
        """
    )


def _move_vendor_items_back_to_brand() -> None:
    """downgrade：把廠商名稱寫回 brand（多個廠商時取排序第一個），避免捨棄關聯表後資訊遺失。"""
    op.execute(
        """
        UPDATE food_items AS f
        SET brand = first_vendor.name
        FROM (
            SELECT DISTINCT ON (fvi.food_item_id) fvi.food_item_id, v.name
            FROM food_vendor_items AS fvi
            JOIN food_vendors AS v ON v.id = fvi.vendor_id
            ORDER BY fvi.food_item_id, v.sort_order, v.id
        ) AS first_vendor
        WHERE f.id = first_vendor.food_item_id AND f.brand IS NULL
        """
    )
