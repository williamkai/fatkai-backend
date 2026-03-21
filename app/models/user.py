from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import ModuleAccessStatus, RoleName
from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .body_metric_log import BodyMetricLog
    from .email_verification_token import EmailVerificationToken
    from .user_module_access import UserModuleAccess
    from .user_profile import UserProfile
    from .user_role import UserRole


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = ({"comment": "使用者帳號主表 (核心登入與權限)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")

    user_uuid: Mapped[str] = mapped_column(
        String(36),
        unique=True,
        index=True,
        default=lambda: str(uuid.uuid4()),
        nullable=False,
        comment="公開唯一識別碼 (UUID)",
    )

    email: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False, comment="電子信箱")
    username: Mapped[str | None] = mapped_column(
        String(50), unique=True, index=True, nullable=True, comment="使用者帳號 (可選)"
    )
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="密碼雜湊 (第三方登入可為空)")

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="帳號狀態 (啟用/停用)")

    role_id: Mapped[int] = mapped_column(
        ForeignKey("user_roles.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
        comment="所屬角色ID",
    )

    role: Mapped[UserRole] = relationship("UserRole", back_populates="users", lazy="joined")
    profile: Mapped[UserProfile] = relationship(
        "UserProfile", back_populates="user", uselist=False, cascade="all, delete-orphan", lazy="selectin"
    )
    module_access: Mapped[list[UserModuleAccess]] = relationship(
        "UserModuleAccess", back_populates="user", cascade="all, delete-orphan", lazy="selectin"
    )
    metric_logs: Mapped[list[BodyMetricLog]] = relationship(
        "BodyMetricLog", back_populates="user", cascade="all, delete-orphan", lazy="selectin"
    )

    email_verification_tokens: Mapped[list[EmailVerificationToken]] = relationship(
        "EmailVerificationToken",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    @property
    def nickname(self) -> str | None:
        """從 profile 關聯取得暱稱，供 Pydantic schema (UserInfo) 直接序列化使用。"""
        return self.profile.nickname if self.profile else None

    @property
    def role_name(self) -> str:
        return self.role.name if self.role else RoleName.USER.value

    @property
    def is_admin(self) -> bool:
        """是否為管理員（避免在 Service 層比對魔法字串）"""
        return self.role_name == RoleName.ADMIN

    @property
    def active_modules(self) -> list[str]:
        """過濾出啟用狀態的模組代碼"""
        if getattr(self, "module_access", None) is None:
            return []
        return [access.module.code for access in self.module_access if access.status == ModuleAccessStatus.ACTIVE]

    @property
    def nickname(self) -> str | None:  # noqa: N802
        return self.profile.nickname if self.profile else None  # type: ignore
