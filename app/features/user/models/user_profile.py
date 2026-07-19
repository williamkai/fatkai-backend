from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.shared.constants import BodyGoalType

if TYPE_CHECKING:
    from app.features.user.models import User


class UserProfile(Base, TimestampMixin):
    __tablename__ = "user_profiles"
    __table_args__ = ({"comment": "使用者詳細個資表 (擴充資訊)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
        comment="關聯使用者ID (一對一)",
    )
    nickname: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="暱稱")
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True, comment="申請用途/個人簡介")
    gender: Mapped[str | None] = mapped_column(String(10), nullable=True, comment="性別 (M/F/O)")
    birthday: Mapped[date | None] = mapped_column(Date, nullable=True, comment="生日")
    avatar_url: Mapped[str | None] = mapped_column(String(2048), nullable=True, comment="大頭貼連結")
    carbs_ratio: Mapped[int] = mapped_column(
        Integer, default=50, server_default="50", nullable=False, comment="預設碳水比例(%)"
    )
    protein_ratio: Mapped[int] = mapped_column(
        Integer, default=20, server_default="20", nullable=False, comment="預設蛋白質比例(%)"
    )
    fat_ratio: Mapped[int] = mapped_column(
        Integer, default=30, server_default="30", nullable=False, comment="預設脂肪比例(%)"
    )
    goal_type: Mapped[str] = mapped_column(
        String(64),
        default=BodyGoalType.MAINTAIN,
        server_default=BodyGoalType.MAINTAIN,
        nullable=False,
        comment=f"飲食目標 ({'/'.join(g.value for g in BodyGoalType)})",
    )

    calorie_offset: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False, comment="熱量缺口預設值 (kcal，負=減重/正=增重)"
    )
    target_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True, comment="目標體重 (kg)")
    preferences: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
        server_default="{}",
        comment="使用者 UI 偏好（模組化 JSON，非業務 profile）",
    )
    user: Mapped[User] = relationship(back_populates="profile", lazy="raise")
