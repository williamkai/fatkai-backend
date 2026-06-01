from __future__ import annotations

from datetime import UTC, datetime

from loguru import logger
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AuthenticationError, NotFoundError, TokenExpiredError
from app.features.auth.schemas.auth_schema import LoginRequest, Token, UserInfo
from app.features.auth.services.token_service import TokenService
from app.features.user.models import User
from app.features.user.repositories import UserRepository
from app.shared.security import TokenUser, verify_password

# Redis key
_BLACKLIST_PREFIX = "token_blacklist:"
_PERMISSION_REAUTH_PREFIX = "permission_reauth:"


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

        return self.build_token_for_user(user)

    async def get_current_user(self, token: str) -> TokenUser:
        """
        解析 token → 查 JTI 黑名單 → 回傳輕量 TokenUser
        完全不查 DB
        """
        payload = self.token_service.decode_access_token(token)
        user_id: int = payload["uid"]
        user_uuid: str = payload["sub"]
        jti: str = payload.get("jti", "")

        # 查黑名單（以 JTI 為 key，只鎖特定那張 token）
        is_blacklisted = await self.redis.exists(f"{_BLACKLIST_PREFIX}{jti}")
        if is_blacklisted:
            raise TokenExpiredError(message="權限已變更，請重新換證")

        # 查權限換證黑名單（模組/角色/狀態變更後需重新換證）
        needs_reauth = await self.redis.exists(f"{_PERMISSION_REAUTH_PREFIX}{user_uuid}")
        if needs_reauth:
            raise TokenExpiredError(message="權限已變更，請重新換證")

        return TokenUser(
            user_id=user_id,
            user_uuid=user_uuid,
            jti=jti,
            role_name=payload.get("role", ""),
            active_modules=payload.get("modules", []),
        )

    async def logout(self, access_token: str | None = None, refresh_token: str | None = None) -> None:
        """解碼 token 取 JTI，各自加入 Redis 黑名單（best-effort，失敗略過）。

        TTL 與 token 本身的有效期一致：
        - access_token  → access_token_expire_minutes * 60 秒
        - refresh_token → refresh_token_expire_days * 86400 秒
        """
        tasks = [
            (access_token, self.token_service.decode_access_token, settings.JWT.access_token_expire_minutes * 60),
            (refresh_token, self.token_service.decode_refresh_token, settings.JWT.refresh_token_expire_days * 86400),
        ]
        for raw_token, decode_fn, ttl in tasks:
            if not raw_token:
                continue
            try:
                jti = decode_fn(raw_token).get("jti")
                if jti:
                    await self.redis.setex(f"{_BLACKLIST_PREFIX}{jti}", ttl, "1")
            except Exception as exc:
                logger.debug(f"logout：token 解碼失敗，略過黑名單: {exc}")

    async def refresh_token(self, refresh_token: str) -> Token:
        """
        換證：從 DB 重查最新權限，簽發新 token 對（新 JTI，舊黑名單不受影響）。
        若 refresh token 的 JTI 已在黑名單（即已登出或已換證），拒絕換證。
        """
        payload = self.token_service.decode_refresh_token(refresh_token)
        user_uuid: str = payload["sub"]
        refresh_jti: str = payload["jti"]
        exp: int = payload["exp"]

        # 查 refresh token 的 JTI 黑名單
        is_blacklisted = await self.redis.exists(f"{_BLACKLIST_PREFIX}{refresh_jti}")
        if is_blacklisted:
            raise AuthenticationError(message="已登出，請重新登入")

        try:
            user = await self.user_repo.get_by_uuid(record_uuid=user_uuid)
        except NotFoundError:
            raise AuthenticationError(message="用戶不存在") from None

        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        # 換證成功，清除權限換證黑名單（新 token 已帶最新權限）
        await self.redis.delete(f"{_PERMISSION_REAUTH_PREFIX}{user_uuid}")

        # 舊 refresh JTI 加入黑名單，防止同一張 refresh token 被重複使用
        # TTL 用 JWT exp 計算剩餘秒數，避免黑名單存太久浪費 Redis
        remaining_ttl = max(int(exp - datetime.now(UTC).timestamp()), 0)
        if remaining_ttl > 0:
            await self.redis.setex(f"{_BLACKLIST_PREFIX}{refresh_jti}", remaining_ttl, "1")

        return self.build_token_for_user(user)

    def build_token_for_user(self, user: User) -> Token:
        """
        統一的 token 簽發邏輯，login 跟 refresh_token 都用這個
        """
        user_info = UserInfo(
            username=user.username,
            nickname=user.nickname,
            gender=user.gender,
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
