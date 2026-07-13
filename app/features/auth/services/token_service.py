from datetime import timedelta
from typing import Any, NotRequired, TypedDict, cast
from uuid import UUID, uuid4

import jwt

from app.core.config import settings
from app.core.exceptions import AuthenticationError, TokenExpiredError
from app.shared.constants import TokenType
from app.utils.date_utils import now_utc

# 定義 Token 類型


class TokenClaims(TypedDict):
    """所有 token 共有的欄位（refresh token 僅含此結構）。"""

    sub: str
    uid: int
    type: str
    jti: str
    exp: int


class AccessTokenClaims(TokenClaims):
    """Access token 額外附帶的權限欄位。

    role／modules／perm_epoch 標為 NotRequired：舊版（欄位新增前簽發）token 可能缺此欄位，
    解析端須以 .get() 搭配預設值處理，滾動部署期間才不會炸掉。
    """

    role: NotRequired[str]
    modules: NotRequired[list[str]]
    perm_epoch: NotRequired[int]


class TokenService:
    def create_access_token(
        self,
        subject: str | UUID,
        role: str,
        modules: list[str] | None,
        uid: int,
        perm_epoch: int,
    ) -> str:
        return self._create_token(
            subject=subject,
            uid=uid,
            token_type=TokenType.ACCESS,
            role=role,
            modules=modules,
            perm_epoch=perm_epoch,
        )

    def create_refresh_token(self, subject: str | UUID, uid: int) -> str:
        # refresh token 只存 uuid，換證時從 DB 重查最新權限
        return self._create_token(subject=subject, uid=uid, token_type=TokenType.REFRESH)

    def decode_access_token(self, token: str) -> AccessTokenClaims:
        """
        解析 Access Token
        回傳: { "sub": uuid, "role": role_name, "modules": [...] }
        """
        return cast(AccessTokenClaims, self._decode(token, expected_type=TokenType.ACCESS))

    def decode_refresh_token(self, token: str) -> TokenClaims:
        """
        解析 Refresh Token
        回傳: 回傳: { "sub": uuid, "uid": id }
        """
        return cast(TokenClaims, self._decode(token, expected_type=TokenType.REFRESH))

    def _create_token(  # noqa: PLR0913 (too many arguments)
        self,
        subject: str | UUID,
        uid: int,
        token_type: TokenType,
        role: str = "",
        modules: list[str] | None = None,
        perm_epoch: int = 0,
    ) -> str:
        if token_type == TokenType.ACCESS:
            delta = timedelta(minutes=settings.JWT.access_token_expire_minutes)
        else:
            delta = timedelta(days=settings.JWT.refresh_token_expire_days)

        to_encode: dict[str, Any] = {
            "exp": now_utc() + delta,
            "sub": str(subject),
            "uid": uid,
            "type": token_type.value,
            "jti": str(uuid4()),
        }

        # access token 才放權限資料
        if token_type == TokenType.ACCESS:
            to_encode["role"] = role
            to_encode["modules"] = modules or []
            to_encode["perm_epoch"] = perm_epoch

        secret = settings.SECRET_KEY.get_secret_value()
        return jwt.encode(to_encode, secret, algorithm=settings.JWT.algorithm)

    def _decode(self, token: str, expected_type: TokenType) -> dict[str, Any]:
        try:
            secret = settings.SECRET_KEY.get_secret_value()
            payload = jwt.decode(token, secret, algorithms=[settings.JWT.algorithm])

            if payload.get("type") != expected_type.value:
                raise AuthenticationError(message="憑證類型錯誤")

            if not payload.get("sub"):
                raise AuthenticationError(message="無效的憑證：缺少用戶標識")

            return payload

        except jwt.ExpiredSignatureError as err:
            msg = "憑證已過期，請重新登入" if expected_type == TokenType.REFRESH else "憑證已過期"
            raise TokenExpiredError(message=msg) from err

        except jwt.InvalidTokenError as err:
            raise AuthenticationError(message="無效的憑證") from err
