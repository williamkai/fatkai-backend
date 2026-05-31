"""
app/features/auth/services/google_oauth_service.py
"""

from __future__ import annotations

import secrets

import httpx
from authlib.integrations.httpx_client import AsyncOAuth2Client
from redis.asyncio import Redis

from app.core.config import settings
from app.core.exceptions import AuthenticationError, ExternalServiceError
from app.shared.types import OAuthUserInfo

# ── Google 端點 ───────────────────────────────────────────────────────────────
_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
_GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
_SCOPES = "openid email profile"

_PKCE_PREFIX = "oauth_pkce:"
_PKCE_TTL = 300


def _redirect_uri() -> str:
    base = str(settings.FRONTEND_URL).rstrip("/")
    uri = f"{base}/auth/google/callback"
    return uri


# ── 主要 Service ──────────────────────────────────────────────────────────────
class GoogleOAuthService:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    # ------------------------------------------------------------------
    # 1. 產生授權 URL，並把 code_verifier 存進 Redis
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
        await self.redis.setex(f"{_PKCE_PREFIX}{state}", _PKCE_TTL, code_verifier)

        return url, state

    # ------------------------------------------------------------------
    # 2. 驗證 state 並取回 code_verifier（內部用）
    # ------------------------------------------------------------------
    async def _pop_code_verifier(self, state: str) -> str:
        """
        從 Redis 取出 code_verifier 並刪除（用過即廢，防重放）。
        取不到代表 state 無效或已過期。
        """
        key = f"{_PKCE_PREFIX}{state}"
        code_verifier: str | None = await self.redis.getdel(key)

        if not code_verifier:
            raise AuthenticationError(message="OAuth state 無效或已過期，請重新登入")

        return code_verifier

    # ------------------------------------------------------------------
    # 3. 處理 callback
    # ------------------------------------------------------------------
    async def handle_callback(self, code: str, state: str) -> OAuthUserInfo:
        """
        回傳 OAuthUserInfo，上層 use case 決定後續 DB 邏輯。

        endpoint 只需傳 code 跟 state，
        code_verifier 由這裡從 Redis 取出，外層完全不感知。
        """
        code_verifier = await self._pop_code_verifier(state)

        # ── Step 1: 用 code + PKCE 換 access_token ────────────────────
        oauth_client = AsyncOAuth2Client(
            client_id=settings.OAUTH.google.client_id,
            client_secret=settings.OAUTH.google.client_secret,
            redirect_uri=_redirect_uri(),
            code_challenge_method="S256",
        )
        try:
            token_data: dict = await oauth_client.fetch_token(
                _GOOGLE_TOKEN_URL,
                code=code,
                code_verifier=code_verifier,
            )
        except Exception as e:
            raise ExternalServiceError(message=f"Google token exchange 失敗: {e}") from e
        finally:
            await oauth_client.aclose()  # type: ignore[attr-defined]

        access_token: str = token_data["access_token"]

        # ── Step 2: 用 access_token 取 userinfo ───────────────────────
        try:
            async with httpx.AsyncClient() as http:
                resp = await http.get(
                    _GOOGLE_USERINFO_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=10,
                )
        except Exception as e:
            raise ExternalServiceError(message=f"Google userinfo 請求失敗: {e}") from e

        if resp.status_code != 200:
            raise ExternalServiceError(message=f"無法取得 Google 使用者資訊: {resp.text}")

        data = resp.json()

        return OAuthUserInfo(
            provider="google",
            provider_id=data["sub"],
            email=data["email"],
            name=data.get("name", ""),
            picture=data.get("picture"),
            email_verified=data.get("email_verified", False),
        )

    # ------------------------------------------------------------------
    # 4. 驗證 Android Google Sign-In 的 id_token
    # ------------------------------------------------------------------
    async def verify_android_id_token(self, id_token: str) -> OAuthUserInfo:
        """
        驗證 Android Google Sign-In SDK 回傳的 id_token。

        Android 端呼叫 setServerClientId(WEB_CLIENT_ID)，
        所以 id_token 的 aud = Web Client ID，後端用同一組 client_id 驗證即可。
        Android OAuth 憑證（套件名稱 + SHA-1）只是 Google 後台白名單，後端不需要知道。
        """
        if not settings.OAUTH.google.client_id:
            raise ExternalServiceError(message="Google OAuth 尚未設定（缺少 client_id）")

        try:
            async with httpx.AsyncClient() as http:
                resp = await http.get(
                    "https://oauth2.googleapis.com/tokeninfo",
                    params={"id_token": id_token},
                    timeout=10,
                )
        except Exception as e:
            raise ExternalServiceError(message=f"Google tokeninfo 請求失敗: {e}") from e

        if resp.status_code != 200:
            raise AuthenticationError(message="無效的 Google id_token")

        data = resp.json()

        # aud 必須是 Web Client ID（Android 端透過 setServerClientId 綁定）
        if data.get("aud") != settings.OAUTH.google.client_id:
            raise AuthenticationError(message="id_token 的 audience 不符，請確認 Android 端使用 Web Client ID")

        if data.get("email_verified") not in (True, "true"):
            raise AuthenticationError(message="Google 帳號的 Email 尚未驗證")

        return OAuthUserInfo(
            provider="google",
            provider_id=data["sub"],
            email=data["email"],
            name=data.get("name", ""),
            picture=data.get("picture"),
            email_verified=True,
        )
