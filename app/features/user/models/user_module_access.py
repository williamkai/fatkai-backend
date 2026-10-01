from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.shared.constants import ModuleAccessStatus

if TYPE_CHECKING:
    from app.features.user.models import SystemModule, User


class UserModuleAccess(Base, TimestampMixin):
    __tablename__ = "user_module_access"
    __table_args__ = (
        UniqueConstraint("user_id", "module_id", name="uq_user_module_access"),
        Index("ix_user_module_access_status", "status"),
        {"comment": "使用者模組授權紀錄 (記錄申請與審核狀態)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="申請者ID",
    )
    module_id: Mapped[int] = mapped_column(
        ForeignKey("system_modules.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="模組ID",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default=ModuleAccessStatus.PENDING,
        nullable=False,
        comment=f"狀態 ({'/'.join(ModuleAccessStatus)})",
    )
    admin_note: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="管理員審核備註")
    # 注意：此欄位目前尚未實作——全 app 沒有任何讀寫路徑，active_modules、token claim、require_module 都不看它，
    # 在 DB 直接設定到期日也不會讓授權過期（Nathan review S11，決議保留欄位）。要啟用需同時實作到期判斷與 epoch 處理。
    expired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="授權到期日 (NULL 表示永久有效)",
    )

    user: Mapped[User] = relationship(back_populates="module_access", lazy="raise")
    module: Mapped[SystemModule] = relationship(back_populates="access_records", lazy="raise")

    @property
    def module_code(self) -> str:
        return self.module.code if self.module else "unknown"

    @property
    def module_name(self) -> str:
        return self.module.name if self.module else "unknown"

    @property
    def username(self) -> str | None:
        return self.user.username if self.user else "unknown"

    @property
    def email(self) -> str:
        return self.user.email if self.user else "unknown"
