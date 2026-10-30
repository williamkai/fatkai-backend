from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import NoReturn

from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    AuthenticationError,
    LogoutRevocationError,
    NotFoundError,
    RedisUnavailableError,
    TokenExpiredError,
)
from app.database.postgres import AsyncSessionLocal
from app.features.auth.schemas.auth_schema import LoginRequest, UserInfo
from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.auth.services.token_service import TokenClaims, TokenService
from app.features.auth.types import AuthTokens
from app.features.user.models import User
from app.features.user.repositories import UserRepository
from app.shared.constants import TOKEN_BLACKLIST_PREFIX, Gender
from app.shared.security import TokenUser, verify_password_async
from app.utils.date_utils import now_utc

_LOGOUT_REVOKE_MAX_ATTEMPTS = 3
_LOGOUT_REVOKE_RETRY_DELAY_SECONDS = 0.05
# refresh 佔用舊 refresh JTI 時寫入的值；logout 撤銷同一個 JTI 時寫入 "1"（覆寫此值）。
# 兩者值不同，refresh 才能在簽發前偵測到「佔用之後、簽發之前被 logout 撤銷」，讓登出優先。
_REFRESH_CLAIM_VALUE = "refreshing"

# 帳號不存在時仍執行一次固定的 bcrypt 比對，避免「帳號不存在」與「密碼錯誤」的回應時間可被區分（timing side-channel）
_DUMMY_PASSWORD_HASH = "$2b$12$BvQ3mEdgSpEIxWwpH6XSmeA6AtGM.QqjDg9SueBtvO1xdAqTg4f.6"  # noqa: S105 (固定 bcrypt hash 常數，非真實密碼)


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        user_repo: UserRepository,
        token_service: TokenService,
        redis: Redis,
        permission_epoch_service: PermissionEpochService,
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.token_service = token_service
        self.redis = redis
        self.permission_epoch_service = permission_epoch_service

    async def login(self, data: LoginRequest) -> AuthTokens:
        user = await self.user_repo.get_by_username(data.username)
        stored_hash = user.password_hash if user and user.password_hash else _DUMMY_PASSWORD_HASH
        password_valid = await verify_password_async(data.password, stored_hash)

        if not user or not user.password_hash or not password_valid:
            raise AuthenticationError(message="帳號或密碼錯誤")

        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        return self.build_token_for_user(user)

    async def get_current_user(self, token: str) -> TokenUser:
        """
        解析 token → 驗證兩層撤銷 → 回傳輕量 TokenUser。

        1. JTI 黑名單：logout 或 refresh 輪轉後作廢「單一張」token（permission_epoch 不變）
        2. permission epoch：管理員變更權限後作廢「該使用者所有舊 perm_epoch」token

        DB 僅在 epoch Cache-Aside miss 時由 PermissionEpochService 查詢。
        """
        payload = self.token_service.decode_access_token(token)
        user_id = payload["uid"]
        user_uuid = payload["sub"]
        jti = payload["jti"]
        token_epoch = payload.get("perm_epoch", 0)
        await self._assert_not_revoked(user_id, jti, token_epoch)

        return TokenUser(
            user_id=user_id,
            user_uuid=user_uuid,
            jti=jti,
            role_name=payload.get("role", ""),
            active_modules=payload.get("modules", []),
            perm_epoch=token_epoch,
        )

    async def assert_session_not_revoked(self, token_user: TokenUser) -> None:
        """長連線（WebSocket）在握手後的每次寫入前重驗撤銷：登出（JTI 黑名單）或權限變更
        （epoch）須立即生效（ADR-0001）。刻意不檢查 exp，自然到期不中斷進行中的連線。"""
        await self._assert_not_revoked(token_user.user_id, token_user.jti, token_user.perm_epoch)

    async def assert_session_not_revoked_detached(self, token_user: TokenUser) -> None:
        """背景任務（如 WS 閒置重驗 watcher）專用：語意同 assert_session_not_revoked，但 epoch 快取 miss
        時改用短命獨立 Session 查 DB 並立即釋放，不碰請求共用的 AsyncSession，避免與同請求的
        其他處理並行使用同一個 Session，也不讓 autobegin transaction 長期占住連線。
        Session 為 lazy 取得連線，Redis 命中時不會佔用任何 DB 連線。"""
        async with AsyncSessionLocal() as detached_session:
            epoch_service = PermissionEpochService(user_repo=UserRepository(detached_session), redis=self.redis)
            await self._assert_not_revoked(
                token_user.user_id, token_user.jti, token_user.perm_epoch, epoch_service=epoch_service
            )

    async def logout(self, refresh_token: str | None, access_token: str | None = None) -> None:
        """解碼 token 取 JTI，各自加入 Redis 黑名單；撤銷失敗則拋 LogoutRevocationError。

        TTL 與 token 本身的有效期一致：
        - access_token  → access_token_expire_minutes * 60 秒
        - refresh_token → refresh_token_expire_days * 86400 秒

        兩個 token 皆可缺省（缺少者略過，例如只剩 access_token 時仍撤銷其 JTI）；
        解碼失敗（過期/無效 token）略過；有 JTI 者須全部成功寫入黑名單後才算登出完成。
        """
        tasks: list[tuple[str | None, Callable[[str], TokenClaims], int]] = [
            (access_token, self.token_service.decode_access_token, settings.JWT.access_token_expire_minutes * 60),
            (refresh_token, self.token_service.decode_refresh_token, settings.JWT.refresh_token_expire_days * 86400),
        ]
        revoke_error: LogoutRevocationError | None = None
        for raw_token, decode_fn, ttl in tasks:
            if not raw_token:
                continue
            try:
                jti = decode_fn(raw_token).get("jti")
            except Exception as exc:
                logger.debug(f"logout：token 解碼失敗，略過黑名單: {exc}")
                continue
            if not jti:
                continue
            try:
                await self._blacklist_jti_with_retry(jti, ttl)
            except LogoutRevocationError as exc:
                # 兩個 JTI 各自獨立嘗試撤銷，其一失敗不得阻擋另一個；彙總後統一拋出
                revoke_error = exc
        if revoke_error is not None:
            raise revoke_error

    async def refresh_token(self, refresh_token: str) -> AuthTokens:
        """
        換證：從 DB 重查最新權限，簽發新 token 對（新 JTI，舊黑名單不受影響）。
        以 Redis SET NX 原子佔用舊 refresh JTI，避免併發換證同時通過檢查。
        DB 讀取與帳號檢查皆在 claim 之前完成，claim 成功後只剩本地簽發，
        避免 claim 後失敗導致原 token 已作廢卻拿不到新 token。
        remaining_ttl <= 0 為 decode 通過後的防禦性拒絕（末秒邊界）。
        """
        payload = self.token_service.decode_refresh_token(refresh_token)
        user_uuid: str = payload["sub"]
        user_id: int = payload["uid"]
        refresh_jti: str = payload["jti"]
        exp: int = payload["exp"]

        remaining_ttl = max(int(exp - now_utc().timestamp()), 0)
        if remaining_ttl <= 0:
            raise TokenExpiredError(message="憑證已過期，請重新登入")

        try:
            user = await self.user_repo.get_full_by_id(user_id=user_id)
        except NotFoundError:
            raise AuthenticationError(message="用戶不存在") from None

        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        if str(user.user_uuid) != user_uuid:
            raise AuthenticationError(message="憑證使用者資訊不一致")

        try:
            claimed = await self.redis.set(
                f"{TOKEN_BLACKLIST_PREFIX}{refresh_jti}",
                _REFRESH_CLAIM_VALUE,
                nx=True,
                ex=remaining_ttl,
            )
        except RedisError as exc:
            self._raise_redis_unavailable("refresh_claim", exc)
        if not claimed:
            raise AuthenticationError(message="已登出，請重新登入")

        await self._ensure_not_logged_out_during_refresh(refresh_jti)
        return self.build_token_for_user(user)

    def build_token_for_user(self, user: User) -> AuthTokens:
        """
        統一的 token 簽發邏輯，login 跟 refresh_token 都用這個
        """
        user_info = UserInfo(
            id=user.id,
            user_uuid=str(user.user_uuid),
            username=user.username,
            nickname=user.nickname,
            gender=Gender(user.gender) if user.gender else None,
            role_name=user.role_name,
            active_modules=user.active_modules,
        )

        access_token = self.token_service.create_access_token(
            subject=user.user_uuid,
            role=str(user.role_name),
            modules=user.active_modules,
            uid=user.id,
            perm_epoch=user.permission_epoch,
        )
        refresh_token = self.token_service.create_refresh_token(
            subject=user.user_uuid,
            uid=user.id,
        )

        return AuthTokens(
            access_token=access_token,
            refresh_token=refresh_token,
            user=user_info,
        )

    async def _ensure_not_logged_out_during_refresh(self, refresh_jti: str) -> None:
        """登出優先：佔用後若同一個 refresh JTI 已被 logout 覆寫，拒絕簽發新 token pair。

        只能縮小而無法消除交錯窗口（logout 若發生在這次檢查之後，新 token 已簽發）。
        Redis 讀取失敗時不拒絕：此時舊 JTI 已被佔用，拒絕會讓使用者無法重試，
        且 logout 的撤銷仍會在其本身的路徑上 fail-closed。
        """
        try:
            current = await self.redis.get(f"{TOKEN_BLACKLIST_PREFIX}{refresh_jti}")
        except RedisError as exc:
            logger.bind(operation="refresh_logout_check", redis_exception=type(exc).__name__).warning(
                "Redis 操作失敗，略過 refresh 與 logout 交錯檢查"
            )
            return
        if current != _REFRESH_CLAIM_VALUE:
            raise AuthenticationError(message="已登出，請重新登入")

    async def _blacklist_jti_with_retry(self, jti: str, ttl: int) -> None:
        """將 JTI 寫入 Redis 黑名單；短暫 Redis 故障時重試，仍失敗則拋 LogoutRevocationError。"""
        key = f"{TOKEN_BLACKLIST_PREFIX}{jti}"
        last_error: RedisError | None = None
        for attempt in range(_LOGOUT_REVOKE_MAX_ATTEMPTS):
            try:
                await self.redis.setex(key, ttl, "1")
                return
            except RedisError as exc:
                last_error = exc
                if attempt < _LOGOUT_REVOKE_MAX_ATTEMPTS - 1:
                    await asyncio.sleep(_LOGOUT_REVOKE_RETRY_DELAY_SECONDS)
        logger.bind(
            operation="logout_revoke",
            redis_exception=type(last_error).__name__,
        ).warning("Redis 撤銷寫入失敗")
        raise LogoutRevocationError() from last_error

    async def _assert_not_revoked(
        self,
        user_id: int,
        jti: str,
        token_epoch: int,
        *,
        epoch_service: PermissionEpochService | None = None,
    ) -> None:
        """兩層撤銷檢查：JTI 黑名單與 permission epoch；Redis 失敗時 fail-closed。
        epoch_service 預設用注入的（請求 Session）；背景任務傳入獨立 Session 版本。"""
        epoch_service = epoch_service or self.permission_epoch_service
        try:
            is_blacklisted = await self.redis.exists(f"{TOKEN_BLACKLIST_PREFIX}{jti}")
            if is_blacklisted:
                raise TokenExpiredError(message="憑證已失效，請重新登入")
            current_epoch = await epoch_service.get_current_for_validation(user_id)
        except RedisError as exc:
            self._raise_redis_unavailable("access_validation", exc)
        if token_epoch < current_epoch:
            raise TokenExpiredError(message="權限已變更，請重新換證")

    @staticmethod
    def _raise_redis_unavailable(operation: str, error: RedisError) -> NoReturn:
        logger.bind(operation=operation, redis_exception=type(error).__name__).warning("Redis 操作失敗")
        raise RedisUnavailableError() from error
