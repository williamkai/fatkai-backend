from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, column, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.shared.constants import ModuleAccessStatus, RoleName

if TYPE_CHECKING:
    from app.features.user.models import UserModuleAccess, UserProfile, UserRole, UserSocialAccount


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (
        # email 一律以小寫儲存：資料庫層保證，繞過應用層入口（手動 SQL、未來新路徑）也不會產生大小寫重複帳號
        CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        # username 保留輸入大小寫；唯一性由小寫值判定。
        Index("uq_users_username_lower", func.lower(column("username")), unique=True),
        {"comment": "使用者帳號主表 (核心登入與權限)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_uuid: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        unique=True,
        index=True,
        default=uuid.uuid4,
        nullable=False,
        comment="公開唯一識別碼 (UUID)",
    )
    email: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False, comment="電子信箱")
    username: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="使用者帳號 (可選)")
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="密碼雜湊 (第三方登入可為空)")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="帳號狀態 (啟用/停用)")
    role_id: Mapped[int] = mapped_column(
        ForeignKey("user_roles.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
        comment="所屬角色ID",
    )
    permission_epoch: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
        comment="權限版本號；管理員變更 role/module/status 時遞增",
    )

    role: Mapped[UserRole] = relationship(lazy="raise")
    profile: Mapped[UserProfile] = relationship(back_populates="user", cascade="all, delete-orphan", lazy="raise")
    module_access: Mapped[list[UserModuleAccess]] = relationship(
        back_populates="user", cascade="all, delete-orphan", lazy="raise"
    )
    social_accounts: Mapped[list[UserSocialAccount]] = relationship(
        back_populates="user", cascade="all, delete-orphan", lazy="raise"
    )

    @property
    def nickname(self) -> str | None:
        """從 profile 關聯取得暱稱，供 Pydantic schema (UserInfo) 直接序列化使用。"""
        return self.profile.nickname if self.profile else None

    @property
    def gender(self) -> str | None:
        """從 profile 關聯取得性別，供 Pydantic schema (UserInfo) 直接序列化使用。"""
        return self.profile.gender if self.profile else None

    @property
    def purpose(self) -> str | None:
        """從 profile 關聯取得申請用途，供 Pydantic schema (UserInfo) 直接序列化使用。"""
        return self.profile.purpose if self.profile else None

    @property
    def role_name(self) -> RoleName:
        return RoleName(self.role.name) if self.role else RoleName.USER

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
