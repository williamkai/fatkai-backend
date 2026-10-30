from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import ARRAY, Boolean, CheckConstraint, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.file.models import FileResource
    from app.features.nutrition.models.food_category import FoodCategory
    from app.features.nutrition.models.food_vendor import FoodVendor
    from app.features.nutrition.models.food_vendor_item import FoodVendorItem
    from app.features.user.models import User


class FoodItem(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "food_items"
    __table_args__ = (
        CheckConstraint("calories >= 0", name="ck_food_item_calories_non_negative"),
        CheckConstraint("protein >= 0", name="ck_food_item_protein_non_negative"),
        CheckConstraint("fat >= 0", name="ck_food_item_fat_non_negative"),
        CheckConstraint("carbohydrates >= 0", name="ck_food_item_carbohydrates_non_negative"),
        CheckConstraint("saturated_fat IS NULL OR saturated_fat >= 0", name="ck_food_item_saturated_fat_non_negative"),
        CheckConstraint("trans_fat IS NULL OR trans_fat >= 0", name="ck_food_item_trans_fat_non_negative"),
        CheckConstraint("sugar IS NULL OR sugar >= 0", name="ck_food_item_sugar_non_negative"),
        CheckConstraint("fiber IS NULL OR fiber >= 0", name="ck_food_item_fiber_non_negative"),
        CheckConstraint("sodium IS NULL OR sodium >= 0", name="ck_food_item_sodium_non_negative"),
        CheckConstraint("caffeine IS NULL OR caffeine >= 0", name="ck_food_item_caffeine_non_negative"),
        Index(
            "uq_food_fork",
            "creator_id",
            "parent_id",
            unique=True,
            postgresql_where=text("parent_id IS NOT NULL AND deleted_at IS NULL"),
        ),
        Index(
            "uq_food_public_root_active",
            text("lower(name)"),
            text("lower(COALESCE(brand, ''))"),
            unique=True,
            postgresql_where=text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
        ),
        Index(
            "ix_food_item_public_category",
            "category_id",
            postgresql_where=text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
        ),
        Index("ix_food_item_allergens", "allergens", postgresql_using="gin"),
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
    brand: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="商品品牌 (不是販售通路，通路見 food_vendor_items)"
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("food_categories.id", ondelete="RESTRICT"),
        index=False,
        nullable=True,
        comment="食物分類ID (系統自有分類)",
    )
    manufacturer: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="製造商名稱")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="描述與備註")
    serving_amount: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), default=Decimal("1.00"), server_default="1.00", nullable=False, comment="每份數量"
    )
    serving_unit: Mapped[str] = mapped_column(String(20), default="g", nullable=False, comment="單位 (g, ml...)")
    total_servings: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), default=Decimal("1.00"), server_default="1.00", nullable=False, comment="包裝總份數"
    )
    calories: Mapped[Decimal] = mapped_column(
        Numeric(10, 1), default=Decimal("0.0"), nullable=False, comment="熱量 (kcal)"
    )
    protein: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), nullable=False, comment="蛋白質 (g)"
    )
    fat: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), nullable=False, comment="脂肪總量 (g)"
    )
    saturated_fat: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="飽和脂肪 (g)")
    trans_fat: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="反式脂肪 (g)")
    carbohydrates: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), nullable=False, comment="碳水總量 (g)"
    )
    sugar: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="糖 (g)")
    fiber: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="膳食纖維 (g)")
    sodium: Mapped[Decimal | None] = mapped_column(Numeric(10, 0), nullable=True, comment="鈉 (mg)")
    caffeine: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True, comment="咖啡因 (mg)")
    allergens: Mapped[list[str] | None] = mapped_column(
        ARRAY(String(30)), nullable=True, comment="過敏原代碼陣列 (NULL=未知；空陣列=來源標示無過敏原)"
    )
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
    external_image_url: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="外部圖片網址 (廠商託管；無自己上傳的圖片時使用)"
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
    vendor_items: Mapped[list[FoodVendorItem]] = relationship(
        back_populates="food_item", cascade="all, delete-orphan", lazy="raise"
    )
    category: Mapped[FoodCategory | None] = relationship(foreign_keys=[category_id], lazy="raise")

    @property
    def vendors(self) -> list[FoodVendor]:
        """回傳已載入的販售廠商（依 sort_order、id 排序）；關聯未載入（noload）時為空清單。"""
        loaded = [item.vendor for item in self.vendor_items if item.vendor is not None]
        return sorted(loaded, key=lambda vendor: (vendor.sort_order, vendor.id))

    @property
    def category_name(self) -> str | None:
        """回傳已載入的分類名稱；未載入（noload）時為 None。"""
        return self.category.name if self.category is not None else None

    @property
    def image_url(self) -> str | None:
        """優先回傳已載入的自有圖片公開網址，否則回傳外部圖片網址。"""
        if self.image_file_id is not None and self.image_file is not None:
            return self.image_file.url
        return self.external_image_url
