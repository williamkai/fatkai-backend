"""新增 Shop 的全部資料表。

商品分類、商品、規格、圖片、貨運方式、Shipping Address、Order、Order Line、Payment。
開發期間的三個遷移檔在合併回 dev 前合成這一個（見 docs/planning/shop.md「遷移檔」）。

Revision ID: d6f07e54cf7a
Revises: c9a5e1b7f3d6
Create Date: 2026-11-13 16:44:54.828484

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d6f07e54cf7a"
down_revision: str | Sequence[str] | None = "c9a5e1b7f3d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "shop_product_categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("name", sa.String(length=50), nullable=False, comment="分類名稱"),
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
        sa.PrimaryKeyConstraint("id"),
        comment="商品分類：系統自有的單層分類，僅 Admin 維護；底下仍有商品時不可刪除，只能停用",
    )
    op.create_index(
        op.f("ix_shop_product_categories_created_at"), "shop_product_categories", ["created_at"], unique=False
    )
    op.create_index(
        "uq_shop_product_category_name", "shop_product_categories", [sa.literal_column("lower(name)")], unique=True
    )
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
    op.create_table(
        "shop_products",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("category_id", sa.Integer(), nullable=False, comment="商品分類ID"),
        sa.Column("name", sa.String(length=100), nullable=False, comment="商品名稱"),
        sa.Column("description", sa.Text(), server_default=sa.text("''"), nullable=False, comment="商品描述 (純文字)"),
        sa.Column("is_listed", sa.Boolean(), server_default=sa.text("false"), nullable=False, comment="是否上架"),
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
        sa.ForeignKeyConstraint(["category_id"], ["shop_product_categories.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        comment="商品：Shop 的展示頁，本身沒有價格；實際被購買的是底下的商品規格",
    )
    op.create_index(op.f("ix_shop_products_category_id"), "shop_products", ["category_id"], unique=False)
    op.create_index(op.f("ix_shop_products_created_at"), "shop_products", ["created_at"], unique=False)
    op.create_index(op.f("ix_shop_products_deleted_at"), "shop_products", ["deleted_at"], unique=False)
    op.create_index(op.f("ix_shop_products_is_listed"), "shop_products", ["is_listed"], unique=False)
    op.create_table(
        "shop_orders",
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
        comment="Order 永久紀錄：付款與履約狀態分開；收件資料及貨運方式保留結帳時的副本",
    )
    op.create_index("ix_shop_order_user_created", "shop_orders", ["user_id", "created_at"], unique=False)
    op.create_index(op.f("ix_shop_orders_created_at"), "shop_orders", ["created_at"], unique=False)
    op.create_index(op.f("ix_shop_orders_fulfilment_status"), "shop_orders", ["fulfilment_status"], unique=False)
    op.create_index(op.f("ix_shop_orders_payment_deadline"), "shop_orders", ["payment_deadline"], unique=False)
    op.create_index(op.f("ix_shop_orders_status"), "shop_orders", ["status"], unique=False)
    op.create_index(op.f("ix_shop_orders_user_id"), "shop_orders", ["user_id"], unique=False)
    op.create_table(
        "shop_product_variants",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("product_id", sa.Integer(), nullable=False, comment="商品ID"),
        sa.Column("name", sa.String(length=50), nullable=False, comment="規格名稱"),
        sa.Column("price", sa.Integer(), nullable=False, comment="價格 (新台幣整數元)"),
        sa.Column(
            "is_listed",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
            comment="是否上架 (商品也上架時才可購買)",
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
        sa.CheckConstraint("price >= 1", name="ck_shop_product_variant_price_min"),
        sa.ForeignKeyConstraint(["product_id"], ["shop_products.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        comment="商品規格：實際被購買的對象，各有名稱與價格；只有一種規格的商品也有一列",
    )
    op.create_index(
        "ix_shop_product_variant_product_order", "shop_product_variants", ["product_id", "sort_order"], unique=False
    )
    op.create_index(op.f("ix_shop_product_variants_created_at"), "shop_product_variants", ["created_at"], unique=False)
    op.create_index(op.f("ix_shop_product_variants_deleted_at"), "shop_product_variants", ["deleted_at"], unique=False)
    op.create_index(
        "uq_shop_product_variant_product_name_active",
        "shop_product_variants",
        ["product_id", sa.literal_column("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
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
        sa.CheckConstraint(
            "(kind = 'home_delivery' AND postal_code IS NOT NULL AND city IS NOT NULL AND district IS NOT NULL AND address_line IS NOT NULL AND store_brand IS NULL AND store_id IS NULL AND store_name IS NULL AND store_address IS NULL) OR (kind = 'store_pickup' AND postal_code IS NULL AND city IS NULL AND district IS NULL AND address_line IS NULL AND store_brand IS NOT NULL AND store_id IS NOT NULL AND store_name IS NOT NULL AND store_address IS NOT NULL)",
            name="ck_shop_shipping_address_kind_fields",
        ),
        sa.CheckConstraint("kind IN ('home_delivery', 'store_pickup')", name="ck_shop_shipping_address_kind"),
        sa.CheckConstraint(
            "store_brand IN ('seven_eleven', 'family_mart', 'hi_life', 'ok_mart')",
            name="ck_shop_shipping_address_store_brand",
        ),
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
    op.create_table(
        "shop_order_lines",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("order_id", sa.Integer(), nullable=False, comment="訂單ID"),
        sa.Column("product_variant_id", sa.Integer(), nullable=False, comment="商品規格ID (僅供追溯)"),
        sa.Column("quantity", sa.Integer(), nullable=False, comment="購買數量"),
        sa.Column("product_name", sa.String(length=100), nullable=False, comment="結帳時的商品名稱"),
        sa.Column("product_variant_name", sa.String(length=50), nullable=False, comment="結帳時的規格名稱"),
        sa.Column("unit_price", sa.Integer(), nullable=False, comment="結帳時的單價 (新台幣整數元)"),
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
    op.create_table(
        "shop_payments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("order_id", sa.Integer(), nullable=False, comment="訂單ID"),
        sa.Column("merchant_trade_no", sa.String(length=20), nullable=False, comment="Shop 發給金流業者的我方交易編號"),
        sa.Column("amount", sa.Integer(), nullable=False, comment="付款金額 (新台幣整數元，至少 1 元)"),
        sa.Column(
            "status", sa.String(length=20), server_default="pending", nullable=False, comment="付款嘗試狀態 (ADR-0016)"
        ),
        sa.Column(
            "needs_refund",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="是否需退款 (Unapplied Payment)",
        ),
        sa.Column("provider_trade_no", sa.String(length=20), nullable=True, comment="金流業者的交易編號"),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True, comment="金流業者回報的付款時間 (UTC)"),
        sa.Column(
            "provider_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment="金流業者通知的原始欄位"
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
        sa.CheckConstraint("NOT needs_refund OR status = 'succeeded'", name="ck_shop_payment_needs_refund_succeeded"),
        sa.CheckConstraint("status IN ('pending', 'succeeded', 'failed', 'superseded')", name="ck_shop_payment_status"),
        sa.CheckConstraint("amount >= 1", name="ck_shop_payment_amount_min"),
        sa.ForeignKeyConstraint(["order_id"], ["shop_orders.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("merchant_trade_no", name="uq_shop_payment_merchant_trade_no"),
        comment="Payment 永久金流紀錄：保留每次付款嘗試與綠界通知，Unapplied Payment 標記需退款",
    )
    op.create_index(op.f("ix_shop_payments_created_at"), "shop_payments", ["created_at"], unique=False)
    op.create_index(op.f("ix_shop_payments_order_id"), "shop_payments", ["order_id"], unique=False)
    op.create_index(op.f("ix_shop_payments_status"), "shop_payments", ["status"], unique=False)
    op.create_index(
        "uq_shop_payment_order_pending",
        "shop_payments",
        ["order_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_table(
        "shop_product_images",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("product_id", sa.Integer(), nullable=False, comment="商品ID"),
        sa.Column("file_resource_id", sa.Integer(), nullable=False, comment="檔案資源ID"),
        sa.Column(
            "sort_order",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
            comment="顯示排序 (小到大，最小者為封面)",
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
        sa.ForeignKeyConstraint(
            ["file_resource_id"],
            ["file_resources.id"],
        ),
        sa.ForeignKeyConstraint(["product_id"], ["shop_products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", "file_resource_id", name="uq_shop_product_image_product_file"),
        comment="商品圖片關聯表：排序最小者為封面",
    )
    op.create_index("ix_shop_product_image_file", "shop_product_images", ["file_resource_id"], unique=False)
    op.create_index(
        "ix_shop_product_image_product_order", "shop_product_images", ["product_id", "sort_order"], unique=False
    )
    op.create_index(op.f("ix_shop_product_images_created_at"), "shop_product_images", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_shop_product_images_created_at"), table_name="shop_product_images")
    op.drop_index("ix_shop_product_image_product_order", table_name="shop_product_images")
    op.drop_index("ix_shop_product_image_file", table_name="shop_product_images")
    op.drop_table("shop_product_images")
    op.drop_index(
        "uq_shop_payment_order_pending", table_name="shop_payments", postgresql_where=sa.text("status = 'pending'")
    )
    op.drop_index(op.f("ix_shop_payments_status"), table_name="shop_payments")
    op.drop_index(op.f("ix_shop_payments_order_id"), table_name="shop_payments")
    op.drop_index(op.f("ix_shop_payments_created_at"), table_name="shop_payments")
    op.drop_table("shop_payments")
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
    op.drop_index(
        "uq_shop_product_variant_product_name_active",
        table_name="shop_product_variants",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_index(op.f("ix_shop_product_variants_deleted_at"), table_name="shop_product_variants")
    op.drop_index(op.f("ix_shop_product_variants_created_at"), table_name="shop_product_variants")
    op.drop_index("ix_shop_product_variant_product_order", table_name="shop_product_variants")
    op.drop_table("shop_product_variants")
    op.drop_index(op.f("ix_shop_orders_user_id"), table_name="shop_orders")
    op.drop_index(op.f("ix_shop_orders_status"), table_name="shop_orders")
    op.drop_index(op.f("ix_shop_orders_payment_deadline"), table_name="shop_orders")
    op.drop_index(op.f("ix_shop_orders_fulfilment_status"), table_name="shop_orders")
    op.drop_index(op.f("ix_shop_orders_created_at"), table_name="shop_orders")
    op.drop_index("ix_shop_order_user_created", table_name="shop_orders")
    op.drop_table("shop_orders")
    op.drop_index(op.f("ix_shop_products_is_listed"), table_name="shop_products")
    op.drop_index(op.f("ix_shop_products_deleted_at"), table_name="shop_products")
    op.drop_index(op.f("ix_shop_products_created_at"), table_name="shop_products")
    op.drop_index(op.f("ix_shop_products_category_id"), table_name="shop_products")
    op.drop_table("shop_products")
    op.drop_index(op.f("ix_shop_shipping_methods_kind"), table_name="shop_shipping_methods")
    op.drop_index(op.f("ix_shop_shipping_methods_is_active"), table_name="shop_shipping_methods")
    op.drop_index(op.f("ix_shop_shipping_methods_deleted_at"), table_name="shop_shipping_methods")
    op.drop_index(op.f("ix_shop_shipping_methods_created_at"), table_name="shop_shipping_methods")
    op.drop_table("shop_shipping_methods")
    op.drop_index("uq_shop_product_category_name", table_name="shop_product_categories")
    op.drop_index(op.f("ix_shop_product_categories_created_at"), table_name="shop_product_categories")
    op.drop_table("shop_product_categories")
