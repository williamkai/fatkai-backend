# app/services/token_service.py
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt

from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, TokenExpiredError

# 定義 Token 類型
TokenType = Literal["access", "refresh"]


class TokenService:
    def create_access_token(self, subject: str, role: str, modules: list[str]) -> str:
        return self._create_token(subject, "access", role=role, modules=modules)

    def create_refresh_token(self, subject: str) -> str:
        # refresh token 只存 uuid，換證時從 DB 重查最新權限
        return self._create_token(subject, "refresh")

    def decode_access_token(self, token: str) -> dict:
        """
        解析 Access Token
        回傳: { "sub": uuid, "role": role_name, "modules": [...] }
        """
        return self._decode(token, expected_type="access")

    def decode_refresh_token(self, token: str) -> str:
        """
        解析 Refresh Token
        回傳: user_uuid
        """
        payload = self._decode(token, expected_type="refresh")
        return payload["sub"]

    def _create_token(
        self,
        subject: str,
        token_type: TokenType,
        role: str = "",
        modules: list[str] | None = None,
    ) -> str:
        if token_type == "access":  # noqa:S105
            delta = timedelta(minutes=settings.JWT.access_token_expire_minutes)
        else:
            delta = timedelta(days=settings.JWT.refresh_token_expire_days)

        to_encode: dict[str, Any] = {
            "exp": datetime.now(UTC) + delta,
            "sub": str(subject),
            "type": token_type,
        }

        # access token 才放權限資料
        if token_type == "access":  # noqa:S105
            to_encode["role"] = role
            to_encode["modules"] = modules or []

        return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.JWT.algorithm)

    def _decode(self, token: str, expected_type: TokenType) -> dict:
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT.algorithm])

            if payload.get("type") != expected_type:
                raise AuthenticationError(message="憑證類型錯誤")

            if not payload.get("sub"):
                raise AuthenticationError(message="無效的憑證：缺少用戶標識")

            return payload

        except jwt.ExpiredSignatureError as err:
            msg = "憑證已過期，請重新登入" if expected_type == "refresh" else "憑證已過期"
            raise TokenExpiredError(message=msg) from err

        except jwt.InvalidTokenError as err:
            raise AuthenticationError(message="無效的憑證") from err
