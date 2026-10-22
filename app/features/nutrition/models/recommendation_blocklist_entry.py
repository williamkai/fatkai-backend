from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.nutrition.models.food_item import FoodItem


class RecommendationBlocklistEntry(Base, TimestampMixin):
    """推薦黑名單：使用者不想在食物推薦中看到的 Public 食物（每位使用者每個食物一筆）。"""

    __tablename__ = "food_recommendation_blocklist"
    __table_args__ = (
        Index("uq_recommendation_blocklist_user_food", "user_id", "food_item_id", unique=True),
        {"comment": "食物推薦黑名單：使用者個人的推薦排除清單，只影響推薦"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False, comment="使用者ID"
    )
    food_item_id: Mapped[int] = mapped_column(
        ForeignKey("food_items.id", ondelete="CASCADE"), index=True, nullable=False, comment="被排除的食物ID"
    )

    food_item: Mapped[FoodItem] = relationship(lazy="raise")
