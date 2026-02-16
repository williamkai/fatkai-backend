from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .file_resource import FileResource
    from .user import User


class FoodItem(Base, TimestampMixin):
    __tablename__ = "food_items"
    __table_args__ = (
        UniqueConstraint("brand", "name", "creator_id", "parent_id", name="uq_food_brand_name_uid"),
        {
            "comment": (
                "食物資料庫：儲存各類食物的營養素資訊。"
                "所有數值皆以『每一份量 (Per Serving)』為基準。"
            )
        },
    )

    # =========================
    # 主鍵與識別
    # =========================
    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
        nullable=False,
        comment="主鍵ID"
    )

    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("food_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="來源食物ID (若是複製或衍生自其他食物，此欄位紀錄來源)"
    )

    # =========================
    # 基礎資訊
    # =========================
    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False, comment="食物名稱")
    brand: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True, comment="品牌名稱 (可為空)")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="描述與備註")

    # =========================
    # 份量基準
    # =========================
    serving_amount: Mapped[float] = mapped_column(Float, default=1.0, nullable=False, comment="每份數量 (數值)")
    serving_unit: Mapped[str] = mapped_column(String(20), default="g", nullable=False, comment="單位 (如: g, ml)")
    total_servings: Mapped[float] = mapped_column(Float, default=1.0, nullable=False, comment="包裝總份數 (參考用)")

    # =========================
    # 營養標示 (Nutrition Facts)
    # 基準：每一份量 (Per Serving)
    # =========================
    calories: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="熱量 (kcal)")
    protein: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="蛋白質 (g)")
    fat: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="脂肪總量 (g)")
    saturated_fat: Mapped[float | None] = mapped_column(Float, nullable=True, comment="飽和脂肪 (g)")
    trans_fat: Mapped[float | None] = mapped_column(Float, nullable=True, comment="反式脂肪 (g)")
    carbohydrates: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="碳水總量 (g)")
    sugar: Mapped[float | None] = mapped_column(Float, nullable=True, comment="糖 (g)")
    fiber: Mapped[float | None] = mapped_column(Float, nullable=True, comment="膳食纖維 (g)")
    sodium: Mapped[float | None] = mapped_column(Float, nullable=True, comment="鈉 (mg)")

    # =========================
    # 權限與管理
    # =========================
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="是否公開 (公共庫/私有)")
    creator_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="建立者ID (系統內建食物可為NULL)"
    )
    last_editor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        comment="最後編輯者ID"
    )

    # =========================
    # Relationships
    # =========================
    creator: Mapped[User] = relationship("User", foreign_keys=[creator_id], lazy="selectin")
    last_editor: Mapped[User] = relationship("User", foreign_keys=[last_editor_id], lazy="selectin")
    parent: Mapped["FoodItem"] = relationship(
        "FoodItem",
        remote_side=[id],
        backref="derived_items",
        lazy="selectin"
    )
    # 圖片資源 (唯讀，透過 Service 操作)
    images: Mapped[list[FileResource]] = relationship(
        "FileResource",
        primaryjoin="and_(foreign(FileResource.resource_id)==FoodItem.id, FileResource.resource_type=='food')",
        viewonly=True,
        lazy="selectin",
        cascade="all, delete-orphan"
    )