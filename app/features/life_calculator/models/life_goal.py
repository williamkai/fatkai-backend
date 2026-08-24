from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin
from app.shared.constants import LifeGoalStatus

if TYPE_CHECKING:
    from app.features.life_calculator.models.life_calculator_person import LifeCalculatorPerson
    from app.features.user.models import User


class LifeGoal(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    """人生目標清單：可綁定某個追蹤對象（例如「陪媽媽環島」），也可以是自己的通用目標。"""

    __tablename__ = "life_goals"
    __table_args__ = (
        Index("ix_life_goals_user_id", "user_id"),
        Index("ix_life_goals_person_id", "person_id"),
        {"comment": "人生目標清單表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="關聯使用者ID",
    )
    person_id: Mapped[int | None] = mapped_column(
        ForeignKey("life_calculator_people.id", ondelete="SET NULL"),
        nullable=True,
        comment="綁定的追蹤對象ID（NULL 代表自己的通用目標）",
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="目標標題")
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="目標日期")
    status: Mapped[str] = mapped_column(
        String(20),
        default=LifeGoalStatus.NOT_STARTED.value,
        server_default=LifeGoalStatus.NOT_STARTED.value,
        nullable=False,
        comment=f"目標狀態 ({'/'.join(s.value for s in LifeGoalStatus)})",
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="備註/進度紀錄")
    target_quantity: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="量化目標總量（例如背 10000 個單字的 10000）；NULL 代表此目標不量化"
    )
    current_quantity: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="量化目標目前累積量；target_quantity 為 NULL 時同為 NULL"
    )
    quantity_unit: Mapped[str | None] = mapped_column(
        String(20), nullable=True, comment="量化單位，例如：單字、公里、頁"
    )
    quantity_step: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="卡片快速加減量的步進值（例如一次 +10）；target_quantity 為 NULL 時同為 NULL"
    )

    user: Mapped[User] = relationship(lazy="raise")
    person: Mapped[LifeCalculatorPerson | None] = relationship(lazy="raise")
