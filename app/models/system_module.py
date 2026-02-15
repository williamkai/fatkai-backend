from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user_module_access import UserModuleAccess

class SystemModule(Base, TimestampMixin):
    __tablename__ = "system_modules"
    __table_args__ = ({"comment": "系統功能模組清單"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, comment="模組代碼 (diet, fitness)")
    name: Mapped[str] = mapped_column(String(50), comment="模組名稱")
    description: Mapped[str | None] = mapped_column(Text, comment="描述")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, comment="是否開放")

    access_records: Mapped[list[UserModuleAccess]] = relationship("UserModuleAccess", back_populates="module")
