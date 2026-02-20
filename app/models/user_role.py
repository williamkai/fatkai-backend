from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User


class UserRole(Base, TimestampMixin):
    __tablename__ = "user_roles"
    __table_args__ = ({"comment": "角色定義表 (RBAC核心)"},)

    # =========================
    # 主鍵與識別
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, comment="角色代碼 (如: admin, user)")
    display_name: Mapped[str] = mapped_column(String(50), nullable=False, comment="顯示名稱 (如: 管理員, 一般會員)")

    # =========================
    # 權限設定
    # =========================
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, comment="是否為新註冊預設角色")
    permissions: Mapped[list[str]] = mapped_column(JSON, default=[], nullable=False, comment="權限清單 (JSON Array)")

    # =========================
    # Relationships
    # =========================
    users: Mapped[list[User]] = relationship("User", back_populates="role")
