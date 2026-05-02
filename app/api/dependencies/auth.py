# app/api/dependencies/auth.py
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPBearer
from fastapi.security.utils import get_authorization_scheme_param

from app.api.dependencies.services import AuthServiceDep
from app.features.auth.services.auth_service import TokenUser
from app.core.exceptions.types import AccessDeniedError, AuthenticationError, TokenExpiredError


class OAuth2DualBearer(HTTPBearer):
    """自定義雙模認證：優先讀取 Cookie，其次讀取 Header"""

    def __init__(self, auto_error: bool = True):
        super().__init__(auto_error=auto_error)

    async def __call__(self, request: Request) -> str | None:  # type: ignore
        # 1. 優先嘗試從 Cookie 獲取
        token = request.cookies.get("access_token")
        if token:
            return token

        # 2. 嘗試從 Header 獲取 (Android / 舊版 Web)
        authorization = request.headers.get("Authorization")
        scheme, param = get_authorization_scheme_param(authorization)
        if authorization and scheme.lower() == "bearer":
            return param

        # Web：access Cookie 過期被瀏覽器移除時不會進 JWT 解碼，改以 refresh Cookie 判斷應換證
        if request.cookies.get("refresh_token"):
            raise TokenExpiredError(message="憑證已過期")

        if self.auto_error:
            raise AuthenticationError(message="未提供認證憑證 (請檢查 Cookie 或 Authorization Header)")
        return None


bearer_scheme = OAuth2DualBearer(auto_error=True)
TokenDep = Annotated[str, Depends(bearer_scheme)]


async def get_current_user(token: TokenDep, service: AuthServiceDep) -> TokenUser:
    # 現在 token 直接是字串了，不需要再呼叫 .credentials
    return await service.get_current_user(token)


CurrentUser = Annotated[TokenUser, Depends(get_current_user)]


async def get_current_superuser(current_user: CurrentUser) -> TokenUser:
    if not current_user.is_admin:
        raise AccessDeniedError(message="權限不足：需要管理員權限")
    return current_user


CurrentSuperUser = Annotated[TokenUser, Depends(get_current_superuser)]
