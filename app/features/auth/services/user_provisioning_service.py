"""新 User 種子流程（Email／OAuth 共用）：Role、模組、Profile、可選 social；不 commit。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError, RoleMissingError
from app.features.auth.types import NewUserData
from app.features.user.models import User, UserProfile
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
    UserSocialAccountRepository,
)
from app.shared.constants import DEFAULT_ACTIVE_MODULES, ModuleAccessStatus


class UserProvisioningService:
    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
        social_repo: UserSocialAccountRepository,
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo
        self.social_repo = social_repo

    async def provision_new_user_uncommitted(
        self,
        *,
        user_data: NewUserData,
        nickname: str | None = None,
        social_provider: str | None = None,
        social_provider_id: str | None = None,
        social_email: str | None = None,
    ) -> User:
        """建立 User + 預設模組 + Profile（可選 social）；僅 flush，不 commit。"""
        if not (role := await self.role_repo.get_default_role()):
            raise RoleMissingError(message="系統錯誤：找不到預設角色")

        if not (new_user := await self.user_repo.create({**user_data, "role_id": role.id})):
            raise DatabaseError(message="建立帳號失敗")

        default_modules = await self.system_module_repo.get_by_codes(DEFAULT_ACTIVE_MODULES)
        await self.user_module_access_repo.create_many(
            [
                {
                    "user_id": new_user.id,
                    "module_id": module.id,
                    "status": ModuleAccessStatus.ACTIVE,
                }
                for module in default_modules
            ]
        )

        if social_provider is not None and social_provider_id is not None:
            await self.social_repo.create_social_account(
                user_id=new_user.id,
                provider=social_provider,
                provider_id=social_provider_id,
                email=social_email,
            )

        self.session.add(UserProfile(user_id=new_user.id, nickname=nickname))
        return new_user
