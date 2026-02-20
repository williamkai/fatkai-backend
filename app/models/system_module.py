from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user_module_access import UserModuleAccess


class SystemModule(Base, TimestampMixin):
    __tablename__ = "system_modules"
    __table_args__ = ({"comment": "系統功能模組清單 (Feature Toggles / 模組開關)"},)

    # =========================
    # 主鍵與識別
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False,
                                      comment="模組代碼 (如: diet, fitness)")
    name: Mapped[str] = mapped_column(String(50), nullable=False, comment="模組顯示名稱")

    # =========================
    # 描述與狀態
    # =========================
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="模組描述與功能說明")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False,
                                            comment="全域啟用狀態 (False則所有人不可用)")

    # =========================
    # Relationships
    # =========================
    access_records: Mapped[list[UserModuleAccess]] = relationship("UserModuleAccess", back_populates="module")
