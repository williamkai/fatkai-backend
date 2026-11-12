"""Google OAuth 授權網址、Token 交換與 UserInfo 傳輸。"""

from typing import Any, cast

import httpx
from authlib.integrations.httpx_client import AsyncOAuth2Client

from app.core.config import settings
from app.core.exceptions import ExternalServiceError, GoogleOAuthUnavailableError
from app.integrations._http import call_external

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
_GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
_SCOPES = "openid email profile"
_TOKEN_TIMEOUT_SECONDS = 5.0  # 沿用 authlib 底層 HTTPX 的預設逾時。
_USERINFO_TIMEOUT_SECONDS = 10.0


def _redirect_uri() -> str:
    return f"{str(settings.FRONTEND_URL).rstrip('/')}/auth/google/callback"


class GoogleOAuthClient:
    """僅處理 Google 通訊，不持有 PKCE 狀態或內部 User 型別。"""

    def build_authorization_url(self, code_verifier: str) -> tuple[str, str]:
        if not settings.OAUTH.google.client_id:
            raise ExternalServiceError(message="Google OAuth 尚未設定")
        client = AsyncOAuth2Client(
            client_id=settings.OAUTH.google.client_id,
            redirect_uri=_redirect_uri(),
            scope=_SCOPES,
            code_challenge_method="S256",
        )
        return client.create_authorization_url(
            _GOOGLE_AUTH_URL,
            code_verifier=code_verifier,
            access_type="offline",
            prompt="select_account",
        )

    async def exchange_token(self, code: str, code_verifier: str) -> str:
        return await call_external(
            "google",
            "token_exchange",
            lambda: self._exchange_token(code, code_verifier),
            timeout=_TOKEN_TIMEOUT_SECONDS,
            unavailable=GoogleOAuthUnavailableError,
        )

    async def fetch_userinfo(self, access_token: str) -> dict[str, Any]:
        return await call_external(
            "google",
            "userinfo",
            lambda: self._fetch_userinfo(access_token),
            timeout=_USERINFO_TIMEOUT_SECONDS,
            unavailable=GoogleOAuthUnavailableError,
        )

    @staticmethod
    async def _exchange_token(code: str, code_verifier: str) -> str:
        client = AsyncOAuth2Client(
            client_id=settings.OAUTH.google.client_id,
            client_secret=settings.OAUTH.google.client_secret,
            redirect_uri=_redirect_uri(),
            code_challenge_method="S256",
        )
        try:
            token_data = await client.fetch_token(
                _GOOGLE_TOKEN_URL,
                code=code,
                code_verifier=code_verifier,
            )
            return token_data["access_token"]
        except httpx.HTTPError, TimeoutError, OSError:
            raise
        except Exception as error:
            raise GoogleOAuthUnavailableError() from error
        finally:
            await cast(httpx.AsyncClient, client).aclose()

    @staticmethod
    async def _fetch_userinfo(access_token: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    _GOOGLE_USERINFO_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=_USERINFO_TIMEOUT_SECONDS,
                )
        except httpx.HTTPError, TimeoutError, OSError:
            raise
        except Exception as error:
            raise GoogleOAuthUnavailableError() from error

        if response.status_code != 200:
            raise httpx.HTTPStatusError("Google UserInfo 回應異常", request=response.request, response=response)
        try:
            return response.json()
        except ValueError as error:
            raise GoogleOAuthUnavailableError() from error
