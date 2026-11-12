"""add_shop_shipping_and_order_tables

Revision ID: 335f87499b30
Revises: 3fe379f600a7
Create Date: 2026-11-12 11:22:22.418319

"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from alembic import op

# Alembic 使用的版本識別。
revision: str = "335f87499b30"
down_revision: str | Sequence[str] | None = "3fe379f600a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """建立貨運方式、收件資料與永久訂單紀錄。"""
    _create_shipping_methods()
    _create_orders()
    _create_shipping_addresses()
    _create_order_lines()


def downgrade() -> None:
    """依外鍵反向順序移除本次新增的四張表。"""
    op.drop_index(op.f("ix_shop_order_lines_product_variant_id"), table_name="shop_order_lines")
    op.drop_index(op.f("ix_shop_order_lines_order_id"), table_name="shop_order_lines")
    op.drop_index(op.f("ix_shop_order_lines_created_at"), table_name="shop_order_lines")
    op.drop_table("shop_order_lines")
    op.drop_index(
        "uq_shop_shipping_address_user_kind_default_active",
        table_name="shop_shipping_addresses",
        postgresql_where=sa.text("is_default IS TRUE AND deleted_at IS NULL"),
    )
    op.drop_index(op.f("ix_shop_shipping_addresses_user_id"), table_name="shop_shipping_addresses")
    op.drop_index(op.f("ix_shop_shipping_addresses_kind"), table_name="shop_shipping_addresses")
    op.drop_index(op.f("ix_shop_shipping_addresses_deleted_at"), table_name="shop_shipping_addresses")
    op.drop_index(op.f("ix_shop_shipping_addresses_created_at"), table_name="shop_shipping_addresses")
    op.drop_table("shop_shipping_addresses")
    op.drop_index(op.f("ix_shop_orders_user_id"), table_name="shop_orders")
    op.drop_index(op.f("ix_shop_orders_status"), table_name="shop_orders")
    op.drop_index(op.f("ix_shop_orders_payment_deadline"), table_name="shop_orders")
    op.drop_index(op.f("ix_shop_orders_fulfilment_status"), table_name="shop_orders")
    op.drop_index(op.f("ix_shop_orders_created_at"), table_name="shop_orders")
    op.drop_index("ix_shop_order_user_created", table_name="shop_orders")
    op.drop_table("shop_orders")
    op.drop_index(op.f("ix_shop_shipping_methods_kind"), table_name="shop_shipping_methods")
    op.drop_index(op.f("ix_shop_shipping_methods_is_active"), table_name="shop_shipping_methods")
    op.drop_index(op.f("ix_shop_shipping_methods_deleted_at"), table_name="shop_shipping_methods")
    op.drop_index(op.f("ix_shop_shipping_methods_created_at"), table_name="shop_shipping_methods")
    op.drop_table("shop_shipping_methods")


def _timestamp_columns() -> list[sa.Column[datetime]]:
    return [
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
    ]


def _create_shipping_methods() -> None:
    op.create_table(
        "shop_shipping_methods",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("name", sa.String(length=100), nullable=False, comment="貨運方式名稱"),
        sa.Column("kind", sa.String(length=20), nullable=False, comment="配送種類"),
        sa.Column("store_brand", sa.String(length=20), nullable=True, comment="超商品牌 (僅超商取貨)"),
        sa.Column("fee", sa.Integer(), nullable=False, comment="固定運費 (新台幣整數元)"),
        sa.Column(
            "free_shipping_threshold",
            sa.Integer(),
            nullable=True,
            comment="商品小計達此金額免運 (新台幣整數元；NULL 表示不免運)",
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False, comment="是否啟用"),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False, comment="顯示排序 (小到大)"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, comment="刪除時間 (NULL 代表未刪除)"),
        *_timestamp_columns(),
        sa.CheckConstraint(
            "(kind = 'home_delivery' AND store_brand IS NULL) OR (kind = 'store_pickup' AND store_brand IS NOT NULL)",
            name="ck_shop_shipping_method_kind_brand",
        ),
        sa.CheckConstraint("kind IN ('home_delivery', 'store_pickup')", name="ck_shop_shipping_method_kind"),
        sa.CheckConstraint(
            "store_brand IN ('seven_eleven', 'family_mart', 'hi_life', 'ok_mart')",
            name="ck_shop_shipping_method_store_brand",
        ),
        sa.CheckConstraint("fee >= 0", name="ck_shop_shipping_method_fee_min"),
        sa.CheckConstraint("free_shipping_threshold >= 0", name="ck_shop_shipping_method_free_shipping_threshold_min"),
        sa.PrimaryKeyConstraint("id"),
        comment="貨運方式：Admin 維護宅配或指定品牌的超商取貨，運費為新台幣整數元",
    )
    op.create_index(op.f("ix_shop_shipping_methods_created_at"), "shop_shipping_methods", ["created_at"], unique=False)
    op.create_index(op.f("ix_shop_shipping_methods_deleted_at"), "shop_shipping_methods", ["deleted_at"], unique=False)
    op.create_index(op.f("ix_shop_shipping_methods_is_active"), "shop_shipping_methods", ["is_active"], unique=False)
    op.create_index(op.f("ix_shop_shipping_methods_kind"), "shop_shipping_methods", ["kind"], unique=False)


def _order_columns() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="購買者ID"),
        sa.Column("order_number", sa.String(length=32), nullable=False, comment="對外訂單編號 (獨立於資料庫主鍵)"),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="pending_payment",
            nullable=False,
            comment="付款狀態 (ADR-0016)",
        ),
        sa.Column(
            "fulfilment_status",
            sa.String(length=20),
            server_default="unfulfilled",
            nullable=False,
            comment="履約狀態 (與付款狀態分開)",
        ),
        sa.Column("subtotal", sa.Integer(), nullable=False, comment="商品小計 (新台幣整數元)"),
        sa.Column("shipping_fee", sa.Integer(), nullable=False, comment="結帳運費 (新台幣整數元，已套用免運門檻)"),
        sa.Column("total", sa.Integer(), nullable=False, comment="應付總金額 (新台幣整數元)"),
        sa.Column(
            "payment_deadline", sa.DateTime(timezone=True), nullable=False, comment="付款期限 (UTC，結帳後 24 小時)"
        ),
        sa.Column("buyer_note", sa.String(length=1000), nullable=True, comment="買家備註"),
        sa.Column("shipping_method_name", sa.String(length=100), nullable=False, comment="結帳時的貨運方式名稱"),
        sa.Column("shipping_kind", sa.String(length=20), nullable=False, comment="結帳時的配送種類"),
        sa.Column("recipient_name", sa.String(length=100), nullable=False, comment="結帳時的收件人姓名"),
        sa.Column("recipient_phone", sa.String(length=20), nullable=False, comment="結帳時的收件人電話"),
        sa.Column("postal_code", sa.String(length=6), nullable=True, comment="結帳時的郵遞區號 (僅宅配)"),
        sa.Column("city", sa.String(length=50), nullable=True, comment="結帳時的縣市 (僅宅配)"),
        sa.Column("district", sa.String(length=50), nullable=True, comment="結帳時的行政區 (僅宅配)"),
        sa.Column("address_line", sa.String(length=255), nullable=True, comment="結帳時的詳細地址 (僅宅配)"),
        sa.Column(
            "store_brand", sa.String(length=20), nullable=True, comment="結帳時的貨運方式與收件門市品牌 (僅超商取貨)"
        ),
        sa.Column("store_id", sa.String(length=20), nullable=True, comment="結帳時的綠界物流地圖門市代碼"),
        sa.Column("store_name", sa.String(length=100), nullable=True, comment="結帳時的門市名稱 (僅超商取貨)"),
        sa.Column("store_address", sa.String(length=255), nullable=True, comment="結帳時的門市地址 (僅超商取貨)"),
        sa.Column("tracking_number", sa.String(length=100), nullable=True, comment="出貨追蹤單號"),
        sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True, comment="出貨時間 (UTC)"),
    ]


def _order_constraints() -> list[sa.Constraint]:
    return [
        sa.CheckConstraint(
            "(shipping_kind = 'home_delivery' AND postal_code IS NOT NULL AND city IS NOT NULL AND district IS NOT NULL AND address_line IS NOT NULL AND store_brand IS NULL AND store_id IS NULL AND store_name IS NULL AND store_address IS NULL) OR (shipping_kind = 'store_pickup' AND postal_code IS NULL AND city IS NULL AND district IS NULL AND address_line IS NULL AND store_brand IS NOT NULL AND store_id IS NOT NULL AND store_name IS NOT NULL AND store_address IS NOT NULL)",
            name="ck_shop_order_shipping_kind_fields",
        ),
        sa.CheckConstraint(
            "fulfilment_status IN ('unfulfilled', 'shipped', 'completed')", name="ck_shop_order_fulfilment_status"
        ),
        sa.CheckConstraint("shipping_kind IN ('home_delivery', 'store_pickup')", name="ck_shop_order_shipping_kind"),
        sa.CheckConstraint(
            "status IN ('pending_payment', 'paid', 'cancelled', 'expired')", name="ck_shop_order_status"
        ),
        sa.CheckConstraint(
            "store_brand IN ('seven_eleven', 'family_mart', 'hi_life', 'ok_mart')", name="ck_shop_order_store_brand"
        ),
        sa.CheckConstraint("shipping_fee >= 0", name="ck_shop_order_shipping_fee_min"),
        sa.CheckConstraint("subtotal >= 0", name="ck_shop_order_subtotal_min"),
        sa.CheckConstraint("total = subtotal + shipping_fee", name="ck_shop_order_total_sum"),
        sa.CheckConstraint("total >= 0", name="ck_shop_order_total_min"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_number", name="uq_shop_order_order_number"),
    ]


def _create_orders() -> None:
    op.create_table(
        "shop_orders",
        *_order_columns(),
        *_timestamp_columns(),
        *_order_constraints(),
        comment="Order 永久紀錄：付款與履約狀態分開；收件資料及貨運方式保留結帳時的副本",
    )
    op.create_index("ix_shop_order_user_created", "shop_orders", ["user_id", "created_at"], unique=False)
    op.create_index(op.f("ix_shop_orders_created_at"), "shop_orders", ["created_at"], unique=False)
    op.create_index(op.f("ix_shop_orders_fulfilment_status"), "shop_orders", ["fulfilment_status"], unique=False)
    op.create_index(op.f("ix_shop_orders_payment_deadline"), "shop_orders", ["payment_deadline"], unique=False)
    op.create_index(op.f("ix_shop_orders_status"), "shop_orders", ["status"], unique=False)
    op.create_index(op.f("ix_shop_orders_user_id"), "shop_orders", ["user_id"], unique=False)


def _shipping_address_checks() -> list[sa.CheckConstraint]:
    return [
        sa.CheckConstraint(
            "(kind = 'home_delivery' AND postal_code IS NOT NULL AND city IS NOT NULL AND district IS NOT NULL AND address_line IS NOT NULL AND store_brand IS NULL AND store_id IS NULL AND store_name IS NULL AND store_address IS NULL) OR (kind = 'store_pickup' AND postal_code IS NULL AND city IS NULL AND district IS NULL AND address_line IS NULL AND store_brand IS NOT NULL AND store_id IS NOT NULL AND store_name IS NOT NULL AND store_address IS NOT NULL)",
            name="ck_shop_shipping_address_kind_fields",
        ),
        sa.CheckConstraint("kind IN ('home_delivery', 'store_pickup')", name="ck_shop_shipping_address_kind"),
        sa.CheckConstraint(
            "store_brand IN ('seven_eleven', 'family_mart', 'hi_life', 'ok_mart')",
            name="ck_shop_shipping_address_store_brand",
        ),
    ]


def _create_shipping_addresses() -> None:
    op.create_table(
        "shop_shipping_addresses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="使用者ID"),
        sa.Column("kind", sa.String(length=20), nullable=False, comment="配送種類"),
        sa.Column("recipient_name", sa.String(length=100), nullable=False, comment="收件人姓名"),
        sa.Column("recipient_phone", sa.String(length=20), nullable=False, comment="收件人電話"),
        sa.Column("postal_code", sa.String(length=6), nullable=True, comment="郵遞區號 (僅宅配)"),
        sa.Column("city", sa.String(length=50), nullable=True, comment="縣市 (僅宅配)"),
        sa.Column("district", sa.String(length=50), nullable=True, comment="行政區 (僅宅配)"),
        sa.Column("address_line", sa.String(length=255), nullable=True, comment="詳細地址 (僅宅配)"),
        sa.Column("store_brand", sa.String(length=20), nullable=True, comment="超商品牌 (僅超商取貨)"),
        sa.Column("store_id", sa.String(length=20), nullable=True, comment="綠界物流地圖門市代碼 (保留前導零)"),
        sa.Column("store_name", sa.String(length=100), nullable=True, comment="門市名稱 (僅超商取貨)"),
        sa.Column("store_address", sa.String(length=255), nullable=True, comment="門市地址 (僅超商取貨)"),
        sa.Column(
            "is_default",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="是否為此種類的預設 Shipping Address",
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, comment="刪除時間 (NULL 代表未刪除)"),
        *_timestamp_columns(),
        *_shipping_address_checks(),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        comment="Shipping Address：User 保存的宅配地址或超商門市，各種類至多一筆未刪除的預設資料",
    )
    op.create_index(
        op.f("ix_shop_shipping_addresses_created_at"), "shop_shipping_addresses", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_shop_shipping_addresses_deleted_at"), "shop_shipping_addresses", ["deleted_at"], unique=False
    )
    op.create_index(op.f("ix_shop_shipping_addresses_kind"), "shop_shipping_addresses", ["kind"], unique=False)
    op.create_index(op.f("ix_shop_shipping_addresses_user_id"), "shop_shipping_addresses", ["user_id"], unique=False)
    op.create_index(
        "uq_shop_shipping_address_user_kind_default_active",
        "shop_shipping_addresses",
        ["user_id", "kind"],
        unique=True,
        postgresql_where=sa.text("is_default IS TRUE AND deleted_at IS NULL"),
    )


def _create_order_lines() -> None:
    op.create_table(
        "shop_order_lines",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("order_id", sa.Integer(), nullable=False, comment="訂單ID"),
        sa.Column("product_variant_id", sa.Integer(), nullable=False, comment="商品規格ID (僅供追溯)"),
        sa.Column("quantity", sa.Integer(), nullable=False, comment="購買數量"),
        sa.Column("product_name", sa.String(length=100), nullable=False, comment="結帳時的商品名稱"),
        sa.Column("product_variant_name", sa.String(length=50), nullable=False, comment="結帳時的規格名稱"),
        sa.Column("unit_price", sa.Integer(), nullable=False, comment="結帳時的單價 (新台幣整數元)"),
        *_timestamp_columns(),
        sa.CheckConstraint("quantity >= 1", name="ck_shop_order_line_quantity_min"),
        sa.CheckConstraint("unit_price >= 0", name="ck_shop_order_line_unit_price_min"),
        sa.ForeignKeyConstraint(["order_id"], ["shop_orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["product_variant_id"], ["shop_product_variants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        comment="Order Line 永久紀錄：保留結帳時的商品名稱、規格名稱及單價，規格外鍵僅供追溯",
    )
    op.create_index(op.f("ix_shop_order_lines_created_at"), "shop_order_lines", ["created_at"], unique=False)
    op.create_index(op.f("ix_shop_order_lines_order_id"), "shop_order_lines", ["order_id"], unique=False)
    op.create_index(
        op.f("ix_shop_order_lines_product_variant_id"), "shop_order_lines", ["product_variant_id"], unique=False
    )
