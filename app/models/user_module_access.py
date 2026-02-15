from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .system_module import SystemModule
    from .user import User


class UserModuleAccess(Base, TimestampMixin):
    """
    使用者功能授權表 (UserModuleAccess)
    用途：紀錄使用者對特定功能的申請與使用狀態 (訂閱/審核紀錄)。
    """
    __tablename__ = "user_module_access"
    __table_args__ = ({"comment": "使用者功能模組授權紀錄"},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        comment="使用者ID"
    )

    module_id: Mapped[int] = mapped_column(
        ForeignKey("system_modules.id", ondelete="CASCADE"),
        comment="模組ID"
    )

    # 這是你最需要的欄位！
    # pending: 申請中 (Admin還沒按同意)
    # active:  已開通 (可以使用功能)
    # rejected: 已拒絕
    # banned:  違規停用
    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        index=True,
        comment="授權狀態 (pending/active/rejected/banned)"
    )

    admin_note: Mapped[str | None] = mapped_column(
        String(255),
        comment="管理員備註 (例如: '未付費' 或 '違規濫用')"
    )

    expired_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        comment="授權到期日 (若為 None 代表永久)"
    )

    # 關聯
    user: Mapped[User] = relationship(back_populates="module_access")
    module: Mapped[SystemModule] = relationship(back_populates="access_records")
