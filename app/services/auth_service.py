# app/services/auth_service.py
from __future__ import annotations

from dataclasses import dataclass, field

from redis.asyncio import Redis

from app.core.constants import RoleName
from app.core.exceptions.types import AuthenticationError, NotFoundError, TokenExpiredError
from app.core.security import verify_password
from app.repositories import UserRepository
from app.schemas.auth_schema import LoginRequest, RefreshTokenInput, Token, UserInfo
from app.services.token_service import TokenService

# Redis key
_BLACKLIST_PREFIX = "token_blacklist:"


@dataclass
class TokenUser:
    """
    從 JWT 解析出來的輕量使用者物件。
    取代 ORM User，避免每次請求都查 DB。
    """

    user_id: int
    user_uuid: str
    role_name: str
    active_modules: list[str] = field(default_factory=list)

    @property
    def is_admin(self) -> bool:
        return self.role_name == RoleName.ADMIN


class AuthService:
    def __init__(self, user_repo: UserRepository, token_service: TokenService, redis: Redis) -> None:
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
        user_uuid: str = payload["sub"]

        # 查黑名單
        is_blacklisted = await self.redis.exists(f"{_BLACKLIST_PREFIX}{user_uuid}")
        if is_blacklisted:
            raise TokenExpiredError(message="權限已變更，請重新換證")
        cache_key = f"uuid_to_id:{user_uuid}"
        cached_id = await self.redis.get(cache_key)
        if cached_id:
            user_id = int(cached_id)
        else:
            user = await self.user_repo.get_by_uuid(user_uuid)
            if not user:
                raise NotFoundError(message="使用者不存在")
            user_id = user.id
            await self.redis.set(cache_key, str(user_id), ex=2592000)

        return TokenUser(
            user_id=user_id,
            user_uuid=user_uuid,
            role_name=payload.get("role", ""),
            active_modules=payload.get("modules", []),
        )

    async def refresh_token(self, data: RefreshTokenInput) -> Token:
        """
        換證：從 DB 重查最新權限，清除黑名單，簽發新 token
        """
        user_uuid = self.token_service.decode_refresh_token(data.refresh_token)

        # 從 DB 取最新資料（這裡才查表）
        user = await self.user_repo.get_by_uuid(record_uuid=user_uuid)
        if not user:
            raise AuthenticationError(message="用戶不存在")
        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        # 換證成功，清除黑名單
        await self.redis.delete(f"{_BLACKLIST_PREFIX}{user_uuid}")

        return self._build_token(user)

    def _build_token(self, user) -> Token:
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
        )
        refresh_token = self.token_service.create_refresh_token(subject=user.user_uuid)

        return Token(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",  # noqa:S106
            user=user_info,
        )
