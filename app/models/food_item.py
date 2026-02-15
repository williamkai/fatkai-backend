from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .file_resource import FileResource
    from .user import User

class FoodItem(Base, TimestampMixin):
    """
        食物營養資料庫 (Food Library)
        對應實體產品包裝上的營養標示。
        """
    __tablename__ = "food_items"
    __table_args__ = (
        UniqueConstraint("brand", "name", "user_id", "original_food_id", name="uq_food_brand_name_uid"),
        {
            "comment": (
                "食物資料庫：儲存各類食物的營養素資訊。 "
                "所有數值皆以『每一份量 (Per Serving)』為基準。"
            )
        },
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # 來源追蹤
    original_food_id: Mapped[int | None] = mapped_column(
        ForeignKey("food_items.id", ondelete="SET NULL"),
        nullable=True,
        comment="來源食物ID"
    )

    # 基礎資訊
    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False, comment="名稱")
    brand: Mapped[str | None] = mapped_column(String(50), index=True, comment="品牌")
    description: Mapped[str | None] = mapped_column(Text, comment="描述")

    # 份量與營養
    serving_amount: Mapped[float] = mapped_column(Float, default=1.0, comment="每份數量")
    serving_unit: Mapped[str] = mapped_column(String(20), default="g", comment="單位")
    total_servings: Mapped[float] = mapped_column(Float, default=1.0, comment="總份數")

    # --- 營養標示 (Nutrition Facts) ---
    calories: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="熱量 (kcal)")
    protein: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="蛋白質 (g)")
    fat: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="脂肪總量 (g)")
    # 🔥 [補齊] 新增詳細脂肪數據
    saturated_fat: Mapped[float | None] = mapped_column(Float, nullable=True, comment="飽和脂肪 (g)")
    trans_fat: Mapped[float | None] = mapped_column(Float, nullable=True, comment="反式脂肪 (g)")
    carbohydrates: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="碳水總量 (g)")
    # 🔥 [補齊] 新增糖與纖維
    sugar: Mapped[float | None] = mapped_column(Float, nullable=True, comment="糖 (g)")
    fiber: Mapped[float | None] = mapped_column(Float, nullable=True, comment="膳食纖維 (g)")
    sodium: Mapped[float | None] = mapped_column(Float, nullable=True, comment="鈉 (mg)")

    # 權限
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, comment="是否公開")
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True, comment="建立者")
    last_editor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), comment="最後編輯者")

    # 關聯：單向指向 User (為了 User 表解耦)
    creator: Mapped[User] = relationship("User", foreign_keys=[user_id])
    last_editor: Mapped[User] = relationship("User", foreign_keys=[last_editor_id])

    original_source: Mapped["FoodItem"] = relationship(
        "FoodItem",
        remote_side=[id],
        backref="derived_items"
    )

    images: Mapped[list[FileResource]] = relationship(
        "FileResource",
        primaryjoin="and_(foreign(FileResource.resource_id)==FoodItem.id, FileResource.resource_type=='food')",
        viewonly=True,  # 建議設為唯讀，新增刪除透過 Service 操作 Repository
        lazy="selectin",
        cascade="all, delete-orphan"  # 刪除食物時，順便把圖片紀錄刪掉 (如果要保留圖片則拿掉這行)
    )
