from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User


class UserRole(Base, TimestampMixin):
    __tablename__ = "user_roles"
    __table_args__ = (
        # is_default 常用於找出預設角色，加索引加速查詢
        Index("ix_user_roles_is_default", "is_default"),
        {"comment": "角色定義表 (RBAC核心)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    # unique=True 在 PostgreSQL 會自動建立唯一索引，不需要額外加 index=True
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, comment="角色代碼 (如: admin, user)")
    display_name: Mapped[str] = mapped_column(String(50), nullable=False, comment="顯示名稱 (如: 管理員, 一般會員)")

    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, comment="是否為新註冊預設角色")

    # 修正：使用 default_factory 避免可變預設值陷阱
    # Python 中 default=[] 是共享同一個 list 物件，會造成資料污染
    permissions: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,  # 使用 callable，每次建立新的 list
        nullable=False,
        comment="權限清單 (JSON Array)",
    )

    users: Mapped[list[User]] = relationship("User", back_populates="role")
