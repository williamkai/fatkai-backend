"""
app/features/auth/services/google_oauth_service.py
"""

from __future__ import annotations

import secrets
from typing import Any, NoReturn, cast

import httpx
from authlib.integrations.httpx_client import AsyncOAuth2Client
from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.exceptions import AuthenticationError, BusinessError, GoogleOAuthUnavailableError, RedisUnavailableError
from app.shared.types import OAuthUserInfo

# ── Google 端點 ───────────────────────────────────────────────────────────────
_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
_GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
_SCOPES = "openid email profile"

_PKCE_PREFIX = "oauth_pkce:"
_PKCE_TTL = 300

# 對應 users.email 欄位長度（String(100)）；超過會在建立帳號時變成 DB 錯誤
_USER_EMAIL_MAX_LENGTH = 100


def _redirect_uri() -> str:
    base = str(settings.FRONTEND_URL).rstrip("/")
    uri = f"{base}/auth/google/callback"
    return uri


class GoogleOAuthService:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    # ------------------------------------------------------------------
    # 產生授權 URL，並把 code_verifier 存進 Redis
    # ------------------------------------------------------------------
    async def get_authorization_url(self) -> tuple[str, str]:
        """
        回傳 (authorization_url, state)

        code_verifier 在這裡直接存進 Redis，
        endpoint 不需要知道 code_verifier 的存在，只需要把 state 回給前端。
        前端存好 state，callback 時帶回來即可。
        """
        code_verifier = secrets.token_urlsafe(64)

        client = AsyncOAuth2Client(
            client_id=settings.OAUTH.google.client_id,
            redirect_uri=_redirect_uri(),
            scope=_SCOPES,
            code_challenge_method="S256",
        )

        url, state = client.create_authorization_url(
            _GOOGLE_AUTH_URL,
            code_verifier=code_verifier,
            access_type="offline",
            prompt="select_account",
        )

        # state 當 key，code_verifier 當 value，5 分鐘後自動過期
        try:
            await self.redis.setex(f"{_PKCE_PREFIX}{state}", _PKCE_TTL, code_verifier)
        except RedisError as error:
            self._raise_redis_unavailable("pkce_store", error)

        return url, state

    # ------------------------------------------------------------------
    # 處理 callback
    # ------------------------------------------------------------------
    async def handle_callback(self, code: str, state: str) -> OAuthUserInfo:
        """
        回傳 OAuthUserInfo，上層 use case 決定後續 DB 邏輯。

        endpoint 只需傳 code 跟 state，
        code_verifier 由這裡從 Redis 取出，外層完全不感知。
        """
        code_verifier = await self._pop_code_verifier(state)

        access_token = await self._exchange_token(code, code_verifier)
        raw_userinfo = await self._fetch_userinfo(access_token)
        return self._build_oauth_user_info(raw_userinfo)

    # ── 私有 ────────────────────────────────────────────────────────────────

    async def _pop_code_verifier(self, state: str) -> str:
        """
        從 Redis 取出 code_verifier 並刪除（用過即廢，防重放）。
        取不到代表 state 無效或已過期。
        """
        key = f"{_PKCE_PREFIX}{state}"
        try:
            code_verifier = await self._getdel_str(self.redis, key)
        except RedisError as error:
            self._raise_redis_unavailable("pkce_pop", error)

        if not code_verifier:
            raise AuthenticationError(message="OAuth state 無效或已過期，請重新登入")

        return code_verifier

    async def _exchange_token(self, code: str, code_verifier: str) -> str:
        """[內部工具] 步驟一：用 code + PKCE 換取 access_token"""
        oauth_client = AsyncOAuth2Client(
            client_id=settings.OAUTH.google.client_id,
            client_secret=settings.OAUTH.google.client_secret,
            redirect_uri=_redirect_uri(),
            code_challenge_method="S256",
        )
        try:
            token_data: dict[str, Any] = await oauth_client.fetch_token(
                _GOOGLE_TOKEN_URL,
                code=code,
                code_verifier=code_verifier,
            )
        except Exception as error:
            self._log_upstream_failure("token_exchange", error)
            raise GoogleOAuthUnavailableError() from error
        finally:
            await oauth_client.aclose()  # type: ignore[attr-defined]

        try:
            return token_data["access_token"]
        except KeyError as error:
            self._log_upstream_failure("token_exchange", error)
            raise GoogleOAuthUnavailableError() from error

    async def _fetch_userinfo(self, access_token: str) -> dict[str, Any]:
        """[內部工具] 步驟二：使用 access_token 獲取 Google UserInfo"""
        try:
            async with httpx.AsyncClient() as http:
                resp = await http.get(
                    _GOOGLE_USERINFO_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=10,
                )
        except Exception as error:
            self._log_upstream_failure("userinfo", error)
            raise GoogleOAuthUnavailableError() from error

        if resp.status_code != 200:
            logger.bind(provider="google", operation="userinfo", upstream_status=resp.status_code).warning(
                "Google OAuth upstream request failed"
            )
            raise GoogleOAuthUnavailableError()

        try:
            return resp.json()
        except ValueError as error:
            self._log_upstream_failure("userinfo", error)
            raise GoogleOAuthUnavailableError() from error

    def _build_oauth_user_info(self, data: dict[str, Any]) -> OAuthUserInfo:
        """[內部工具] 步驟三：解析回應並組裝成系統內部的 OAuthUserInfo 模型"""
        try:
            provider_id: str = data["sub"]
            email: str = data["email"]
        except KeyError as error:
            self._log_upstream_failure("userinfo", error)
            raise GoogleOAuthUnavailableError() from error

        if data.get("email_verified") not in (True, "true"):
            raise AuthenticationError(message="Google 帳號的 Email 尚未驗證")

        if len(email) > _USER_EMAIL_MAX_LENGTH:
            raise BusinessError(message=f"Google 帳號的 Email 長度超過 {_USER_EMAIL_MAX_LENGTH} 字元，無法建立帳號")

        return OAuthUserInfo(
            provider="google",
            provider_id=provider_id,
            email=email,
            name=data.get("name", ""),
            picture=data.get("picture"),
            email_verified=True,
        )

    @staticmethod
    def _log_upstream_failure(operation: str, error: Exception) -> None:
        logger.bind(
            provider="google",
            operation=operation,
            exception_type=type(error).__name__,
        ).warning("Google OAuth upstream request failed")

    @staticmethod
    async def _getdel_str(redis: Redis, key: str) -> str | None:
        """
        連線池設定 decode_responses=True，執行期回傳一定是 str；
        redis-py 8.x 型別標註變寬鬆（統一含 bytes），此處用 cast 收斂回實際型別。
        """
        return cast("str | None", await redis.getdel(key))

    @staticmethod
    def _raise_redis_unavailable(operation: str, error: RedisError) -> NoReturn:
        logger.bind(provider="google", operation=operation, redis_exception=type(error).__name__).warning(
            "Google OAuth Redis 操作失敗"
        )
        raise RedisUnavailableError() from error
