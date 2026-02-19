# app/api/dependencies/auth.py
from typing import Annotated, TYPE_CHECKING
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

# 👇 [新增] 引入 Exception 用來報錯
from app.core.exceptions.types import AccessDeniedError
from app.api.dependencies.services import AuthServiceDep

if TYPE_CHECKING:
    from app.models.user import User

bearer_scheme = HTTPBearer()
TokenDep = Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)]


# ==========================================
#  1. 原有的：取得一般使用者
# ==========================================
async def get_current_user(
        credentials: TokenDep,
        service: AuthServiceDep
) -> "User":
    token = credentials.credentials
    return await service.get_current_user(token)


# 這是 API 最常用的依賴之一
CurrentUser = Annotated["User", Depends(get_current_user)]


# ==========================================
#  2. 👇 [新增]：取得超級管理員
# ==========================================
async def get_current_superuser(
        # 🔥 重點在這裡：我們直接依賴上面的 get_current_user
        # 這代表：先跑完上面的驗證，拿到 user 後，再進來這裡執行
        current_user: "User" = Depends(get_current_user),
) -> "User":
    """
    驗證是否為超級管理員
    邏輯：
    1. 先透過 get_current_user 確認 token 有效且帳號存在
    2. 檢查 user.role.name 是否為 "admin"
    """
    # 這裡假設你的 UserRole table 裡，管理員的 name 是 'admin'
    # 因為你的 User model 設定了 lazy="joined"，所以可以直接讀取 role
    if not current_user.role or current_user.role.name != "admin":
        raise AccessDeniedError(message="權限不足：需要管理員權限")

    return current_user


# 定義新的型別，給 Admin API 使用
CurrentSuperUser = Annotated["User", Depends(get_current_superuser)]