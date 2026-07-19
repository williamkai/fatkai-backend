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


async def get_current_user(token: TokenDep, service: AuthServiceDep) -> TokenUser:
    return await service.get_current_user(token)


CurrentUser = Annotated[TokenUser, Depends(get_current_user)]


async def get_current_superuser(current_user: CurrentUser) -> TokenUser:
    if not current_user.is_admin:
        raise AccessDeniedError(message="權限不足：需要管理員權限")
    return current_user


CurrentSuperUser = Annotated[TokenUser, Depends(get_current_superuser)]
