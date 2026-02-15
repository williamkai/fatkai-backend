from __future__ import annotations
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, String, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user_module_access import UserModuleAccess
    from .user_profile import UserProfile
    from .user_role import UserRole


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = ({"comment": "使用者帳號主表 (僅存核心登入資訊)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_uuid: Mapped[str] = mapped_column(
        String(36),
        unique=True,
        index=True,
        default=lambda: str(uuid.uuid4()),
        nullable=False,
        comment="公開的唯一識別碼 (UUID)"
    )

    email: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False, comment="電子信箱")
    username: Mapped[str | None] = mapped_column(String(50), unique=True, index=True, comment="登入帳號")
    password_hash: Mapped[str | None] = mapped_column(String(255), comment="密碼雜湊")

    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, comment="帳號啟用狀態 (0:停用, 1:啟用)"
    )

    role_id: Mapped[int] = mapped_column(
        ForeignKey("user_roles.id", ondelete="RESTRICT"),
        default=1,  # 假設 1 是 User
        comment="所屬角色ID"
    )

    # --- 系統關聯 (只保留這些) ---
    role: Mapped["UserRole"] = relationship("UserRole", back_populates="users")

    # 個人資料 (一對一)
    profile: Mapped["UserProfile"] = relationship(
        "UserProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan"
    )

    # 模組權限 (一對多)
    module_access: Mapped[list["UserModuleAccess"]] = relationship(
        "UserModuleAccess",
        back_populates="user",
        cascade="all, delete-orphan"
    )