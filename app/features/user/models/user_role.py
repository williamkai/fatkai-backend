from __future__ import annotations

from sqlalchemy import JSON, Boolean, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin


class UserRole(Base, TimestampMixin):
    __tablename__ = "user_roles"
    __table_args__ = (
        Index("ix_user_roles_is_default", "is_default"),
        Index(
            "uq_user_roles_one_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default IS TRUE"),
        ),
        {"comment": "角色定義表 (RBAC核心)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, comment="角色代碼 (如: admin, user)")
    display_name: Mapped[str] = mapped_column(String(50), nullable=False, comment="顯示名稱 (如: 管理員, 一般會員)")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, comment="是否為新註冊預設角色")
    permissions: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
        comment="權限清單 (JSON Array)",
    )
