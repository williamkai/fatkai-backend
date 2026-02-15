from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import JSON, BigInteger, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User


class UserRole(Base, TimestampMixin):
    """
    角色表 (UserRoles)
    用途：定義使用者的「身份等級」。
    例如：
    1. Super Admin (擁有所有權限)
    2. User (一般註冊用戶)
    """
    __tablename__ = "user_roles"
    __table_args__ = ({"comment": "角色定義表：區分管理員與一般用戶"},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    name: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        index=True,
        comment="角色代碼 (如: admin, user)"
    )

    display_name: Mapped[str] = mapped_column(
        String(50),
        comment="顯示名稱 (如: 超級管理員)"
    )

    is_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        comment="是否為註冊時的預設角色 (通常 User 為 True)"
    )

    # 這裡保留 JSON 是為了後台管理方便
    # 例如 Admin 有 ["system:log_view", "user:delete"]
    # 一般 User 這裡是空的 []
    permissions: Mapped[list[str]] = mapped_column(
        JSON,
        default=[],
        server_default="[]",
        comment="技術權限清單 (JSON格式)，例如: ['user:delete', 'system:config']"
    )

    # 關聯
    users: Mapped[list[User]] = relationship(back_populates="role")
