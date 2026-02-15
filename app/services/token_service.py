# app/services/token_service.py
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt

from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, TokenExpiredError

# 定義 Token 類型，增加程式碼可讀性與 IDE 支援
TokenType = Literal["access", "refresh"]


class TokenService:
    """
    JWT Token 服務
    負責處理 Token 的簽發 (Encode) 與 解析 (Decode)
    注意：此服務為純 CPU 運算，無需 async
    """

    def create_access_token(self, subject: str | Any) -> str:
        """建立 Access Token"""
        return self._create_token(subject, "access")

    def create_refresh_token(self, subject: str | Any) -> str:
        """建立 Refresh Token"""
        return self._create_token(subject, "refresh")

    def _create_token(self, subject: str | Any, token_type: TokenType) -> str:
        """
        核心簽發邏輯：統一處理時間計算與加密
        """
        # 1. 根據類型自動決定過期時間 (收斂邏輯)
        if token_type == "access":
            delta = timedelta(minutes=settings.auth.access_token_expire_minutes)
        else:
            delta = timedelta(days=settings.auth.refresh_token_expire_days)

        # 2. 建立 Payload
        to_encode = {
            "exp": datetime.now(UTC) + delta,
            "sub": str(subject),
            "type": token_type
        }

        # 3. 加密回傳
        return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.auth.algorithm)

    def decode_token(self, token: str) -> str:
        """
        解析並驗證 Token
        :return: User UUID (sub)
        """
        try:
            payload = jwt.decode(
                token,
                settings.SECRET_KEY,
                algorithms=[settings.auth.algorithm]
            )

            # 使用 Guard Clause 快速失敗
            if not (user_uuid := payload.get("sub")):
                raise AuthenticationError(message="無效的憑證：缺少用戶標識")

            return user_uuid

        except jwt.ExpiredSignatureError as err:
            raise TokenExpiredError(message="憑證已過期，請重新登入") from err

        except jwt.InvalidTokenError as err:
            raise AuthenticationError(message="無效的憑證") from err