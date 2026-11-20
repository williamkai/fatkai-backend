from sqlalchemy import Boolean, CheckConstraint, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.shared.constants import ConvenienceStoreBrand, ShippingKind


class ShippingMethod(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "shop_shipping_methods"
    __table_args__ = (
        CheckConstraint(
            f"kind IN ({', '.join(repr(kind.value) for kind in ShippingKind)})",
            name="ck_shop_shipping_method_kind",
        ),
        CheckConstraint(
            f"store_brand IN ({', '.join(repr(brand.value) for brand in ConvenienceStoreBrand)})",
            name="ck_shop_shipping_method_store_brand",
        ),
        CheckConstraint(
            "(kind = 'home_delivery' AND store_brand IS NULL) OR (kind = 'store_pickup' AND store_brand IS NOT NULL)",
            name="ck_shop_shipping_method_kind_brand",
        ),
        CheckConstraint("fee >= 0", name="ck_shop_shipping_method_fee_min"),
        CheckConstraint("free_shipping_threshold >= 0", name="ck_shop_shipping_method_free_shipping_threshold_min"),
        {"comment": "貨運方式：Admin 維護宅配或指定品牌的超商取貨，運費為新台幣整數元"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="貨運方式名稱")
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True, comment="配送種類")
    store_brand: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="超商品牌 (僅超商取貨)")
    fee: Mapped[int] = mapped_column(Integer, nullable=False, comment="固定運費 (新台幣整數元)")
    free_shipping_threshold: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="商品小計達此金額免運 (新台幣整數元；NULL 表示不免運)"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False, index=True, comment="是否啟用"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False, comment="顯示排序 (小到大)"
    )
