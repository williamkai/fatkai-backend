# app/services/token_service.py
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, TokenExpiredError


class TokenService:
    """
    JWT Token 服務
    負責處理 Token 的簽發 (Encode) 與 解析 (Decode)
    """

    def create_access_token(self, subject: str | Any) -> str:
        """建立 Access Token (短效期)"""
        return self._create_token(
            subject=subject,
            expires_delta=timedelta(minutes=settings.auth.access_token_expire_minutes),
            token_type="access"  # noqa: S106
        )

    def create_refresh_token(self, subject: str | Any) -> str:
        """建立 Refresh Token (長效期)"""
        return self._create_token(
            subject=subject,
            expires_delta=timedelta(days=settings.auth.refresh_token_expire_days),
            token_type="refresh"  # noqa: S106
        )

    def _create_token(self, subject: str | Any, expires_delta: timedelta, token_type: str) -> str:
        expire = datetime.now(UTC) + expires_delta
        to_encode = {
            "exp": expire,
            "sub": str(subject),
            "type": token_type
        }
        return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.auth.algorithm)

    def decode_token(self, token: str) -> str:
        """
        解析並驗證 Token
        :return: User UUID (sub)
        :raises: TokenExpiredError, AuthenticationError
        """
        try:
            payload = jwt.decode(
                token,
                settings.SECRET_KEY,
                algorithms=[settings.auth.algorithm]
            )
            user_uuid: str | None = payload.get("sub")
            if user_uuid is None:
                raise AuthenticationError(message="無效的憑證：缺少用戶標識")
            return user_uuid

        except jwt.ExpiredSignatureError as err:
            raise TokenExpiredError(message="憑證已過期，請重新登入") from err

        except jwt.InvalidTokenError as err:
            raise AuthenticationError(message="無效的憑證") from err
