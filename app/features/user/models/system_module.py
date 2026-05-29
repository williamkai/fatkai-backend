from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.shared.constants import ModuleCode

if TYPE_CHECKING:
    from app.features.user.models import UserModuleAccess


class SystemModule(Base, TimestampMixin):
    __tablename__ = "system_modules"
    __table_args__ = ({"comment": "系統功能模組清單 (Feature Toggles / 模組開關)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")
    code: Mapped[ModuleCode] = mapped_column(
        String(50),
        unique=True,
        index=True,
        nullable=False,
        comment=f"模組代碼 ({', '.join(m.value for m in ModuleCode)})",
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False, comment="模組顯示名稱")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="模組描述與功能說明")
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, comment="全域啟用狀態 (False則所有人不可用)"
    )

    access_records: Mapped[list[UserModuleAccess]] = relationship(
        "UserModuleAccess", back_populates="module", lazy="selectin"
    )
