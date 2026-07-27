from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import APIKeyCookie

from app.api.dependencies.providers.services import AuthServiceDep
from app.core.exceptions.types import AccessDeniedError, AuthenticationError, TokenExpiredError
from app.shared.security import TokenUser


class AccessTokenCookie(APIKeyCookie):
    """只接受 HttpOnly access_token Cookie 的認證 dependency。"""

    def __init__(self, auto_error: bool = True) -> None:
        super().__init__(name="access_token", scheme_name="AccessTokenCookie", auto_error=False)
        self._raise_on_missing = auto_error

    async def __call__(self, request: Request) -> str | None:  # type: ignore[override]
        token = await super().__call__(request)
        if token:
            return token
        if request.cookies.get("refresh_token"):
            raise TokenExpiredError(message="憑證已過期")
        if self._raise_on_missing:
            raise AuthenticationError(message="未提供認證 Cookie")
        return None


cookie_scheme = AccessTokenCookie(auto_error=True)
TokenDep = Annotated[str, Depends(cookie_scheme)]


class RefreshTokenCookie(APIKeyCookie):
    """僅供 generated OpenAPI 宣告 refresh_token Cookie security scheme；實際讀取與錯誤訊息仍由 endpoint 自行處理。"""

    def __init__(self) -> None:
        super().__init__(name="refresh_token", scheme_name="RefreshTokenCookie", auto_error=False)


refresh_cookie_scheme = RefreshTokenCookie()
RefreshCookieDep = Annotated[str | None, Depends(refresh_cookie_scheme)]


class AccessTokenCookieDoc(APIKeyCookie):
    """僅供 generated OpenAPI 宣告 access_token Cookie security scheme；實際讀取與錯誤訊息仍由 endpoint 自行處理。"""

    def __init__(self) -> None:
        super().__init__(name="access_token", scheme_name="AccessTokenCookie", auto_error=False)


access_token_cookie_doc_scheme = AccessTokenCookieDoc()
AccessTokenCookieDocDep = Annotated[str | None, Depends(access_token_cookie_doc_scheme)]


async def get_current_user(token: TokenDep, service: AuthServiceDep) -> TokenUser:
    return await service.get_current_user(token)


CurrentUser = Annotated[TokenUser, Depends(get_current_user)]


async def get_current_superuser(current_user: CurrentUser) -> TokenUser:
    if not current_user.is_admin:
        raise AccessDeniedError(message="權限不足：需要管理員權限")
    return current_user


CurrentSuperUser = Annotated[TokenUser, Depends(get_current_superuser)]
