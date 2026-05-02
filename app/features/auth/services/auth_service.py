# app/services/auth_service.py
from __future__ import annotations

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, NotFoundError, TokenExpiredError
from app.shared.security import TokenUser, verify_password
from app.features.auth.schemas.auth_schema import LoginRequest, Token, UserInfo
from app.features.auth.services.token_service import TokenService
from app.features.user.models.user import User
from app.features.user.repositories.user_repo import UserRepository

# Redis key
_BLACKLIST_PREFIX = "token_blacklist:"


class AuthService:
    def __init__(
        self, session: AsyncSession, user_repo: UserRepository, token_service: TokenService, redis: Redis
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.token_service = token_service
        self.redis = redis

    async def login(self, data: LoginRequest) -> Token:
        user = await self.user_repo.get_by_username(data.username)

        if not user or not user.password_hash or not verify_password(data.password, user.password_hash):
            raise AuthenticationError(message="帳號或密碼錯誤")

        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        return self._build_token(user)

    async def get_current_user(self, token: str) -> TokenUser:
        """
        解析 token → 查黑名單 → 回傳輕量 TokenUser
        完全不查 DB
        """
        payload = self.token_service.decode_access_token(token)
        user_id: int = payload["uid"]
        user_uuid: str = payload["sub"]

        # 查黑名單
        is_blacklisted = await self.redis.exists(f"{_BLACKLIST_PREFIX}{user_uuid}")
        if is_blacklisted:
            raise TokenExpiredError(message="權限已變更，請重新換證")

        return TokenUser(
            user_id=user_id,
            user_uuid=user_uuid,
            role_name=payload.get("role", ""),
            active_modules=payload.get("modules", []),
        )

    async def logout(self, user_uuid: str) -> None:
        """將 user_uuid 加入 Redis 黑名單，使所有現有 token 立即失效。
        TTL 設為 refresh token 有效期，確保黑名單覆蓋整個 token 生命週期。
        """
        ttl = settings.JWT.refresh_token_expire_days * 86400
        await self.redis.setex(f"{_BLACKLIST_PREFIX}{user_uuid}", ttl, "1")

    async def refresh_token(self, refresh_token: str) -> Token:
        """
        換證：從 DB 重查最新權限，清除黑名單，簽發新 token。
        若使用者已登出（黑名單中），拒絕換證。
        """
        payload = self.token_service.decode_refresh_token(refresh_token)
        user_uuid: str = payload["sub"]

        # 黑名單檢查：已登出的 user 不允許用 refresh token 取得新憑證
        is_blacklisted = await self.redis.exists(f"{_BLACKLIST_PREFIX}{user_uuid}")
        if is_blacklisted:
            raise AuthenticationError(message="已登出，請重新登入")

        try:
            user = await self.user_repo.get_by_uuid(record_uuid=user_uuid)
        except NotFoundError:
            raise AuthenticationError(message="用戶不存在")

        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        await self.redis.delete(f"{_BLACKLIST_PREFIX}{user_uuid}")

        return self._build_token(user)

    def _build_token(self, user: User) -> Token:
        """
        統一的 token 簽發邏輯，login 跟 refresh_token 都用這個
        """
        user_info = UserInfo(
            username=user.username,
            nickname=user.nickname,
            role_name=user.role_name,
            active_modules=user.active_modules,
        )

        access_token = self.token_service.create_access_token(
            subject=user.user_uuid,
            role=str(user.role_name),
            modules=user.active_modules,
            uid=user.id,
        )
        refresh_token = self.token_service.create_refresh_token(
            subject=user.user_uuid,
            uid=user.id,
        )

        return Token(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",  # noqa:S106
            user=user_info,
        )
