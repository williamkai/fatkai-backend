from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.shared.constants import ConvenienceStoreBrand, ShippingKind


class ShippingAddress(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "shop_shipping_addresses"
    __table_args__ = (
        CheckConstraint(
            f"kind IN ({', '.join(repr(kind.value) for kind in ShippingKind)})",
            name="ck_shop_shipping_address_kind",
        ),
        CheckConstraint(
            f"store_brand IN ({', '.join(repr(brand.value) for brand in ConvenienceStoreBrand)})",
            name="ck_shop_shipping_address_store_brand",
        ),
        CheckConstraint(
            "(kind = 'home_delivery' AND postal_code IS NOT NULL AND city IS NOT NULL "
            "AND district IS NOT NULL AND address_line IS NOT NULL AND store_brand IS NULL "
            "AND store_id IS NULL AND store_name IS NULL AND store_address IS NULL) OR "
            "(kind = 'store_pickup' AND postal_code IS NULL AND city IS NULL "
            "AND district IS NULL AND address_line IS NULL AND store_brand IS NOT NULL "
            "AND store_id IS NOT NULL AND store_name IS NOT NULL AND store_address IS NOT NULL)",
            name="ck_shop_shipping_address_kind_fields",
        ),
        Index(
            "uq_shop_shipping_address_user_kind_default_active",
            "user_id",
            "kind",
            unique=True,
            postgresql_where=text("is_default IS TRUE AND deleted_at IS NULL"),
        ),
        {"comment": "Shipping Address：User 保存的宅配地址或超商門市，各種類至多一筆未刪除的預設資料"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True, comment="使用者ID"
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True, comment="配送種類")
    recipient_name: Mapped[str] = mapped_column(String(100), nullable=False, comment="收件人姓名")
    recipient_phone: Mapped[str] = mapped_column(String(20), nullable=False, comment="收件人電話")
    postal_code: Mapped[str | None] = mapped_column(String(6), nullable=True, comment="郵遞區號 (僅宅配)")
    city: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="縣市 (僅宅配)")
    district: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="行政區 (僅宅配)")
    address_line: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="詳細地址 (僅宅配)")
    store_brand: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="超商品牌 (僅超商取貨)")
    store_id: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="綠界物流地圖門市代碼 (保留前導零)")
    store_name: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="門市名稱 (僅超商取貨)")
    store_address: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="門市地址 (僅超商取貨)")
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
        comment="是否為此種類的預設 Shipping Address",
    )
