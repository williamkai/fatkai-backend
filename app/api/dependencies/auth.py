from typing import Annotated, TYPE_CHECKING
from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.api.dependencies.services import get_auth_service
from app.services.auth_service import AuthService

if TYPE_CHECKING:
    from app.models.user import User

bearer_scheme = HTTPBearer()
TokenDep = Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)]

async def get_current_user(
    credentials: TokenDep,
    service: Annotated[AuthService, Depends(get_auth_service)]
) -> "User":
    token = credentials.credentials
    return await service.get_current_user(token)

CurrentUser = Annotated["User", Depends(get_current_user)]