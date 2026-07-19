from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.file.models import FileResource
    from app.features.user.models import User


class FoodItem(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "food_items"
    __table_args__ = (
        Index(
            "uq_food_fork",
            "creator_id",
            "parent_id",
            unique=True,
            postgresql_where=text("parent_id IS NOT NULL"),
        ),
        Index(
            "uq_food_public_root_active",
            text("lower(name)"),
            text("lower(COALESCE(brand, ''))"),
            unique=True,
            postgresql_where=text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
        ),
        Index("ix_food_item_public_name", "is_public", "name"),
        Index("ix_food_item_creator", "creator_id", "is_public"),
        {"comment": "食物資料庫：儲存各類食物的營養素資訊，數值以每一份量為基準"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("food_items.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
        comment="來源食物ID (Fork 來源)",
    )
    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False, comment="食物名稱")
    brand: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True, comment="品牌名稱")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="描述與備註")
    serving_amount: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), default=Decimal("1.00"), server_default="1.00", nullable=False, comment="每份數量"
    )
    serving_unit: Mapped[str] = mapped_column(String(20), default="g", nullable=False, comment="單位 (g, ml...)")
    total_servings: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), default=Decimal("1.00"), server_default="1.00", nullable=False, comment="包裝總份數"
    )
    calories: Mapped[Decimal] = mapped_column(
        Numeric(10, 1), default=Decimal("0.0"), server_default="0.0", nullable=False, comment="熱量 (kcal)"
    )
    protein: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), server_default="0.00", nullable=False, comment="蛋白質 (g)"
    )
    fat: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), server_default="0.00", nullable=False, comment="脂肪總量 (g)"
    )
    saturated_fat: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="飽和脂肪 (g)")
    trans_fat: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="反式脂肪 (g)")
    carbohydrates: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), server_default="0.00", nullable=False, comment="碳水總量 (g)"
    )
    sugar: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="糖 (g)")
    fiber: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="膳食纖維 (g)")
    sodium: Mapped[Decimal | None] = mapped_column(Numeric(10, 0), nullable=True, comment="鈉 (mg)")
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="是否公開")
    creator_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="建立者ID (系統內建食物可為 NULL)",
    )
    last_editor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="最後編輯者ID",
    )
    image_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("file_resources.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="代表圖片檔案ID",
    )

    creator: Mapped[User | None] = relationship(foreign_keys=[creator_id], lazy="raise")
    last_editor: Mapped[User | None] = relationship(foreign_keys=[last_editor_id], lazy="raise")
    parent: Mapped[FoodItem | None] = relationship(remote_side=[id], back_populates="derived_items", lazy="raise")
    derived_items: Mapped[list[FoodItem]] = relationship(
        back_populates="parent", cascade="save-update, merge", lazy="raise"
    )
    image_file: Mapped[FileResource | None] = relationship(foreign_keys=[image_file_id], lazy="raise")

    @property
    def image_url(self) -> str | None:
        """回傳已載入代表圖片的公開網址。"""
        if self.image_file_id is None:
            return None
        return self.image_file.url if self.image_file else None
