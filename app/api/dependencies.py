# app/api/dependencies.py
from typing import Annotated

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.session import get_db
from app.models.user import User
from app.models.user_role import UserRole

# 引用 Barrel Pattern
from app.repositories import UserRepository, UserRoleRepository
from app.services import AuthService, TokenService, UserService

# 1. DB Session
DBSessionDep = Annotated[AsyncSession, Depends(get_db)]

# 定義 OAuth2 Scheme (Swagger UI 用)
reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login"
)

# --- Repositories (顯式定義，方便 IDE 跳轉與除錯) ---
def get_user_repo(db: DBSessionDep) -> UserRepository:
    return UserRepository(model=User, db=db)

def get_role_repo(db: DBSessionDep) -> UserRoleRepository:
    return UserRoleRepository(model=UserRole, db=db)

# --- Services (組裝工廠) ---

# TokenService 是獨立的工具服務
def get_token_service() -> TokenService:
    return TokenService()

# AuthService 需要依賴 Repo 和 TokenService
def get_auth_service(
        user_repo: Annotated[UserRepository, Depends(get_user_repo)],
        role_repo: Annotated[UserRoleRepository, Depends(get_role_repo)],
        token_service: Annotated[TokenService, Depends(get_token_service)]
) -> AuthService:
    return AuthService(user_repo=user_repo, role_repo=role_repo, token_service=token_service)

# 🔥 新增 UserService 的依賴注入
def get_user_service(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    role_repo: Annotated[UserRoleRepository, Depends(get_role_repo)],
) -> UserService:
    return UserService(user_repo=user_repo, role_repo=role_repo)

# --- 🔥 關鍵：登入驗證守門員 (Security Guard) ---
TokenDep = Annotated[str, Depends(reusable_oauth2)]

async def get_current_user(
        token: TokenDep,
        service: Annotated[AuthService, Depends(get_auth_service)]  # 👈 改為注入 Service
) -> User:
    """
    透過 AuthService 解析 Token 並回傳當前使用者
    完全符合 Router -> Service 的分層規範
    """
    return await service.get_current_user(token)


# 簡寫類型，方便 API 使用
CurrentUser = Annotated[User, Depends(get_current_user)]
