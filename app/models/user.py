from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user_module_access import UserModuleAccess
    from .user_profile import UserProfile
    from .user_role import UserRole


class User(Base, TimestampMixin):
    __tablename__ = "users"  # 建議用複數
    __table_args__ = ({"comment": "使用者帳號主表"},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    uuid: Mapped[str] = mapped_column(
        String(36),
        unique=True,
        index=True,
        default=lambda: str(uuid.uuid4()),
        comment="公開的唯一識別碼 (給前端用)"
    )

    username: Mapped[str] = mapped_column(String(50), unique=True, index=True, comment="登入帳號")
    email: Mapped[str] = mapped_column(String(100), unique=True, index=True, comment="信箱")
    hashed_password: Mapped[str] = mapped_column(String(255), comment="密碼雜湊")

    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, comment="帳號啟用狀態 (0:停用, 1:啟用)"
    )

    role_id: Mapped[int] = mapped_column(
        ForeignKey("user_roles.id", ondelete="RESTRICT"),
        comment="所屬角色ID"
    )

    # 關聯定義
    role: Mapped[UserRole] = relationship(back_populates="users")

    profile: Mapped[UserProfile] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan"
    )

    # 這裡讓你方便查詢該用戶所有的功能狀態
    module_access: Mapped[list[UserModuleAccess]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan"
    )
