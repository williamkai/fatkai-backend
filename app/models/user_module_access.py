from __future__ import annotations
from datetime import datetime
from typing import TYPE_CHECKING
from sqlalchemy import DateTime, ForeignKey, String, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .system_module import SystemModule
    from .user import User


class UserModuleAccess(Base, TimestampMixin):
    __tablename__ = "user_module_access"
    __table_args__ = ({"comment": "使用者模組授權紀錄"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    module_id: Mapped[int] = mapped_column(ForeignKey("system_modules.id", ondelete="CASCADE"))

    status: Mapped[str] = mapped_column(String(20), default="pending", comment="狀態: pending/active/rejected")
    admin_note: Mapped[str | None] = mapped_column(String(255), comment="審核備註")
    expired_at: Mapped[datetime | None] = mapped_column(DateTime, comment="到期日")

    user: Mapped["User"] = relationship("User", back_populates="module_access")
    module: Mapped["SystemModule"] = relationship("SystemModule", back_populates="access_records")