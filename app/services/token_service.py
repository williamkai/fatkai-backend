# app/services/token_service.py
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt

from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, TokenExpiredError

# 定義 Token 類型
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
        # 1. 根據類型自動決定過期時間
        if token_type == "access":  # noqa: S105
            delta = timedelta(minutes=settings.jwt.access_token_expire_minutes)
        else:
            delta = timedelta(days=settings.jwt.refresh_token_expire_days)

        # 2. 建立 Payload
        to_encode = {
            "exp": datetime.now(UTC) + delta,
            "sub": str(subject),
            "type": token_type,  # 🔥 寫入類型，以便解析時驗證
        }

        # 3. 加密回傳
        return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.jwt.algorithm)

    def _create_token_with_delta(self, subject, token_type, delta):
        to_encode = {
            "exp": datetime.now(UTC) + delta,
            "sub": str(subject),
            "type": token_type,
        }
        return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.jwt.algorithm)

    def decode_token(self, token: str) -> str:
        """
        解析並驗證 Access Token (預設行為)
        :return: User UUID (sub)
        """
        return self._decode(token, expected_type="access")

    def verify_refresh_token(self, token: str) -> str:
        """
        解析並驗證 Refresh Token (換證專用)
        :return: User UUID (sub)
        """
        return self._decode(token, expected_type="refresh")

    def _decode(self, token: str, expected_type: str) -> str:
        """
        [內部核心] 解析並驗證 Token 類型與內容
        """
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.jwt.algorithm])

            # 1. 嚴格檢查 Token 類型 (防止拿 Access Token 當 Refresh Token 用)
            token_type = payload.get("type")
            if token_type != expected_type:
                raise AuthenticationError(message="憑證類型錯誤")

            # 2. 檢查是否有用戶標識
            if not (user_uuid := payload.get("sub")):
                raise AuthenticationError(message="無效的憑證：缺少用戶標識")

            return user_uuid

        except jwt.ExpiredSignatureError as err:
            # 區分錯誤訊息，讓前端比較好判斷
            msg = "憑證已過期，請重新登入" if expected_type == "refresh" else "憑證已過期"
            raise TokenExpiredError(message=msg) from err

        except jwt.InvalidTokenError as err:
            raise AuthenticationError(message="無效的憑證") from err
