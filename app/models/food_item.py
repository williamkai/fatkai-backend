from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .file_resource import FileResource
    from .user import User


class FoodItem(Base, TimestampMixin):
    __tablename__ = "food_items"
    __table_args__ = (
        UniqueConstraint("brand", "name", "creator_id", "parent_id", name="uq_food_brand_name_uid"),
        Index("ix_food_item_public_name", "is_public", "name"),
        Index("ix_food_item_creator", "creator_id", "is_public"),
        {"comment": "食物資料庫：儲存各類食物的營養素資訊，數值以每一份量為基準"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")

    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("food_items.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="來源食物ID (Fork 來源)",
    )

    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False, comment="食物名稱")
    brand: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True, comment="品牌名稱")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="描述與備註")

    serving_amount: Mapped[float] = mapped_column(Float, default=1.0, nullable=False, comment="每份數量")
    serving_unit: Mapped[str] = mapped_column(String(20), default="g", nullable=False, comment="單位 (g, ml...)")
    total_servings: Mapped[float] = mapped_column(Float, default=1.0, nullable=False, comment="包裝總份數")

    calories: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="熱量 (kcal)")
    protein: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="蛋白質 (g)")
    fat: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="脂肪總量 (g)")
    saturated_fat: Mapped[float | None] = mapped_column(Float, nullable=True, comment="飽和脂肪 (g)")
    trans_fat: Mapped[float | None] = mapped_column(Float, nullable=True, comment="反式脂肪 (g)")
    carbohydrates: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="碳水總量 (g)")
    sugar: Mapped[float | None] = mapped_column(Float, nullable=True, comment="糖 (g)")
    fiber: Mapped[float | None] = mapped_column(Float, nullable=True, comment="膳食纖維 (g)")
    sodium: Mapped[float | None] = mapped_column(Float, nullable=True, comment="鈉 (mg)")

    is_public: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="是否公開")
    creator_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="建立者ID (系統內建食物可為 NULL)",
    )
    # 修正：加入 index=True，更新操作後常需要查詢「最後編輯者是誰」
    last_editor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="最後編輯者ID",
    )

    creator: Mapped[User | None] = relationship("User", foreign_keys=[creator_id], lazy="selectin")
    last_editor: Mapped[User | None] = relationship("User", foreign_keys=[last_editor_id], lazy="selectin")
    parent: Mapped[FoodItem | None] = relationship(
        "FoodItem", remote_side=[id], backref="derived_items", lazy="selectin"
    )

    # 修正：移除 cascade="all, delete-orphan"
    # viewonly=True 的 relationship 不能有 cascade 寫入操作，兩者互相矛盾
    # 圖片刪除應透過 FileResource 本身的 FK CASCADE 處理
    images: Mapped[list[FileResource]] = relationship(
        "FileResource",
        primaryjoin="and_(foreign(FileResource.resource_id)==FoodItem.id, FileResource.resource_type=='food')",
        viewonly=True,
        lazy="selectin",
    )
