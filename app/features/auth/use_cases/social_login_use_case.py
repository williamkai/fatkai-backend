"""
app/features/auth/use_cases/social_login_use_case.py

職責：
  接收 provider + code + state，路由到對應的 OAuth service 取得 OAuthUserInfo，
  再決定要找哪個 user 或建立新 user，最後組好 Token 回傳。

流程：
  1. 根據 provider 呼叫對應 service.handle_callback() 取得 OAuthUserInfo
  2. 查 user_social_accounts（provider + provider_id）
     → 有綁定記錄 → 直接取 user
  3. 沒有 → 查 users.email
     → email 已存在 → 綁定到既有 user，補建 social_account 記錄
  4. 都沒有 → 建立全新 user（password_hash=None）+ social_account
  5. 呼叫 auth_service.build_token_for_user(user) 組 Token
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, DatabaseError, ExternalServiceError, RoleMissingError
from app.features.auth.schemas.auth_schema import Token
from app.features.auth.services import AuthService, GoogleOAuthService
from app.features.user.models import User, UserProfile
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
    UserSocialAccountRepository,
)
from app.shared.constants import DEFAULT_ACTIVE_MODULES, ModuleAccessStatus
from app.shared.types import OAuthUserInfo


class SocialLoginUseCase:
    def __init__(  # noqa
        self,
        session: AsyncSession,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        social_repo: UserSocialAccountRepository,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
        auth_service: AuthService,
        google_service: GoogleOAuthService,
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.social_repo = social_repo
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo
        self.auth_service = auth_service
        self.google_service = google_service

    async def execute(self, provider: str, code: str, state: str) -> Token:
        if provider == "google":
            user_info = await self.google_service.handle_callback(code=code, state=state)
        else:
            raise ExternalServiceError(message=f"不支援的登入方式: {provider}")

        user = await self._find_or_create_user(user_info)
        # get_full_by_id 確保 role + module_access 都 eager loaded，
        # build_token_for_user 才不會觸發 lazy load 報錯
        full_user = await self.user_repo.get_full_by_id(user.id)
        return self.auth_service.build_token_for_user(full_user)

    async def execute_with_id_token(self, id_token: str) -> Token:
        """
        Android Google Sign-In 流程：
        接收 Google Sign-In SDK 產生的 id_token，驗證後走 find-or-create user。
        """
        user_info = await self.google_service.verify_android_id_token(id_token)
        user = await self._find_or_create_user(user_info)
        full_user = await self.user_repo.get_full_by_id(user.id)
        return self.auth_service.build_token_for_user(full_user)

    # ── 私有：找或建立 user ────────────────────────────────────────────────────
    async def _find_or_create_user(self, user_info: OAuthUserInfo) -> User:
        # 1. 查 social_account（最精確，有就直接用）
        social = await self.social_repo.get_by_provider(
            provider=user_info.provider,
            provider_id=user_info.provider_id,
        )
        if social:
            # get_by_provider 已 joinedload user，直接取用不需再查一次 DB
            if social.user is None:
                raise DatabaseError(message="OAuth 綁定記錄指向不存在的使用者")
            if not social.user.is_active:
                raise AuthenticationError(message="帳號已被停用")
            return social.user

        # 2. 查 email（沒有 social_account，但 email 已有本地帳號）
        existing_user = await self.user_repo.get_by_email(user_info.email)
        if existing_user:
            if not existing_user.is_active:
                raise AuthenticationError(message="帳號已被停用")
            # 補建 social_account，下次直接走路徑 1
            await self.social_repo.create_social_account(
                user_id=existing_user.id,
                provider=user_info.provider,
                provider_id=user_info.provider_id,
                email=user_info.email,
            )
            await self.session.commit()
            return existing_user

        # 3. 全新使用者：建 user + social_account
        return await self._create_new_oauth_user(user_info)

    async def _create_new_oauth_user(self, user_info: OAuthUserInfo) -> User:
        # 跟 verify_email 邏輯一樣：動態查預設角色
        role = await self.role_repo.get_default_role()
        if not role:
            raise RoleMissingError(message="系統錯誤：找不到預設角色")

        new_user = await self.user_repo.create(
            {
                "email": user_info.email,
                "username": None,  # 第三方登入不需要 username
                "password_hash": None,  # 第三方登入沒有密碼
                "is_active": user_info.email_verified,  # 僅 provider 已驗證 email 才直接啟用
                "role_id": role.id,
            }
        )
        if not new_user:
            raise DatabaseError(message="建立帳號失敗")

        modules = await self.system_module_repo.get_active_by_codes(DEFAULT_ACTIVE_MODULES)
        for module in modules:
            await self.user_module_access_repo.create(
                {
                    "user_id": new_user.id,
                    "module_id": module.id,
                    "status": ModuleAccessStatus.ACTIVE,
                }
            )

        # 建立 social_account 綁定
        await self.social_repo.create_social_account(
            user_id=new_user.id,
            provider=user_info.provider,
            provider_id=user_info.provider_id,
            email=user_info.email,
        )

        profile = UserProfile(user_id=new_user.id, nickname=user_info.name)
        self.session.add(profile)

        await self.session.commit()
        return new_user
