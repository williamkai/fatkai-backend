from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .system_module import SystemModule
    from .user import User


class UserModuleAccess(Base, TimestampMixin):
    __tablename__ = "user_module_access"
    __table_args__ = ({"comment": "使用者模組授權紀錄 (記錄申請與審核狀態)"},)

    # =========================
    # 主鍵與外鍵
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="申請者ID"
    )
    module_id: Mapped[int] = mapped_column(
        ForeignKey("system_modules.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="模組ID"
    )

    # =========================
    # 授權狀態
    # =========================
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False,
                                        comment="狀態 (pending/active/rejected)")
    admin_note: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="管理員審核備註")
    expired_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="授權到期日 (NULL表示永久)")

    # =========================
    # Relationships
    # =========================
    user: Mapped[User] = relationship("User", back_populates="module_access", lazy="joined")
    module: Mapped[SystemModule] = relationship("SystemModule", back_populates="access_records", lazy="joined")

    # =========================
    # Helper Properties (Flatten)
    # =========================
    @property
    def module_code(self) -> str:
        return self.module.code if self.module else "unknown"

    @property
    def module_name(self) -> str:
        return self.module.name if self.module else "unknown"

    # 🔥 [新增] 讓 Schema 可以直接讀取使用者資訊
    @property
    def username(self) -> str:
        return self.user.username if self.user else "unknown"

    @property
    def email(self) -> str:
        return self.user.email if self.user else "unknown"
