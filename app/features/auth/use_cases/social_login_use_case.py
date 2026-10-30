"""
app/features/auth/use_cases/social_login_use_case.py

職責：
  接收 provider + code + state，路由到對應的 OAuth service 取得 OAuthUserInfo，
  再決定要找哪個 user 或建立新 user，最後組好後端內部 token pair。

流程：
  1. 根據 provider 呼叫對應 service.handle_callback() 取得 OAuthUserInfo
  2. 查 user_social_accounts（provider + provider_id）
     → 有綁定記錄 → 直接取 user
  3. 沒有 → 查 users.email
     → email 已存在 → 綁定到既有 user，補建 social_account 記錄
  4. 都沒有 → 建立全新 user（password_hash=None）+ social_account
  5. 呼叫 auth_service.build_token_for_user(user) 組內部 token pair
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, ConflictError, DatabaseError, ExternalServiceError
from app.features.auth.services import AuthService, GoogleOAuthService, UserProvisioningService
from app.features.auth.types import AuthTokens, NewUserData
from app.features.user.models import User
from app.features.user.repositories import UserRepository, UserSocialAccountRepository
from app.shared.types import OAuthUserInfo

# 對應 UserProfile.nickname 的 String(50)
_NICKNAME_MAX_LENGTH = 50


class SocialLoginUseCase:
    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_repo: UserRepository,
        social_repo: UserSocialAccountRepository,
        user_provisioning: UserProvisioningService,
        auth_service: AuthService,
        google_service: GoogleOAuthService,
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.social_repo = social_repo
        self.user_provisioning = user_provisioning
        self.auth_service = auth_service
        self.google_service = google_service

    async def execute(self, provider: str, code: str, state: str) -> AuthTokens:
        if provider == "google":
            user_info = await self.google_service.handle_callback(code=code, state=state)
        else:
            raise ExternalServiceError(message=f"不支援的登入方式: {provider}")

        user = await self._find_or_create_user(user_info)
        # get_full_by_id 確保 role + module_access 都 eager loaded，
        # build_token_for_user 才不會觸發 lazy load 報錯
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
            return await self._link_social_to_existing_user(existing_user, user_info)

        # 3. 全新使用者：建 user + social_account
        return await self._create_new_oauth_user(user_info)

    async def _link_social_to_existing_user(self, existing_user: User, user_info: OAuthUserInfo) -> User:
        """並行 callback 同時首次綁定既有帳號時，loser 撞 provider identity unique；
        與全新 User 分支相同，rollback 後重讀 winner 綁定，不回 500。"""
        try:
            await self.social_repo.create_social_account(
                user_id=existing_user.id,
                provider=user_info.provider,
                provider_id=user_info.provider_id,
                email=user_info.email,
            )
            await self.session.commit()
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                return await self._resolve_oauth_create_conflict(user_info, db_err)
            raise
        return existing_user

    async def _create_new_oauth_user(self, user_info: OAuthUserInfo) -> User:
        try:
            new_user = await self.user_provisioning.provision_new_user_uncommitted(
                user_data=NewUserData(
                    email=user_info.email.lower(),
                    username=None,
                    password_hash=None,
                    is_active=user_info.email_verified,
                ),
                nickname=self._normalize_nickname(user_info.name),
                social_provider=user_info.provider,
                social_provider_id=user_info.provider_id,
                social_email=user_info.email,
            )
            await self.session.commit()
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                return await self._resolve_oauth_create_conflict(user_info, db_err)
            raise
        return new_user

    async def _resolve_oauth_create_conflict(self, user_info: OAuthUserInfo, cause: Exception) -> User:
        """並行 OAuth callback 建立或綁定同一 identity 的 unique 競態：rollback 後重讀 winner，視為既有使用者登入。"""
        await self.session.rollback()
        social = await self.social_repo.get_by_provider(
            provider=user_info.provider,
            provider_id=user_info.provider_id,
        )
        if social is not None:
            if social.user is None:
                raise DatabaseError(message="OAuth 綁定記錄指向不存在的使用者") from cause
            if not social.user.is_active:
                raise AuthenticationError(message="帳號已被停用") from cause
            return social.user

        existing_user = await self.user_repo.get_by_email(user_info.email)
        if existing_user is not None:
            if not existing_user.is_active:
                raise AuthenticationError(message="帳號已被停用") from cause
            return existing_user

        raise ConflictError(message="登入時發生暫時性衝突，請重新登入") from cause

    @staticmethod
    def _normalize_nickname(name: str) -> str | None:
        """Google 顯示名稱可能超過 UserProfile.nickname 上限；去除空白後截斷，空字串視為未設定。"""
        return name.strip()[:_NICKNAME_MAX_LENGTH] or None
