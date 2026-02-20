from typing import Annotated

from fastapi import Depends

from app.repositories import (
    FoodItemRepository,
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)

# 引入 Service 類別
from app.services import AdminService, AuthService, FoodItemService, TokenService, UserService

# 引入 Repos 工廠
from .repos import get_food_item_repo, get_role_repo, get_system_module_repo, get_user_module_access_repo, get_user_repo

# --- 1. 定義 Service Factory (組裝邏輯) ---
# 這裡負責把 Repo 塞進 Service 裡

def get_token_service() -> TokenService:
    return TokenService()

def get_auth_service(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    token_service: Annotated[TokenService, Depends(get_token_service)]
) -> AuthService:
    return AuthService(user_repo, token_service)

def get_user_service(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    role_repo: Annotated[UserRoleRepository, Depends(get_role_repo)],
) -> UserService:
    return UserService(user_repo, role_repo)

def get_food_service(
    food_repo: Annotated[FoodItemRepository, Depends(get_food_item_repo)]
) -> FoodItemService:
    return FoodItemService(food_repo)

def get_admin_service(
    system_module_repo:Annotated[SystemModuleRepository, Depends(get_system_module_repo)],
    user_module_access_repo:Annotated[UserModuleAccessRepository, Depends(get_user_module_access_repo)],
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
)->AdminService:
    return AdminService(system_module_repo, user_module_access_repo, user_repo)
# --- 2. 定義依賴注入別名 (Router 專用) ---
# 🔥 這是關鍵！在 Router 只要用這些 Type 就好，看起來超乾淨

TokenServiceDep = Annotated[TokenService, Depends(get_token_service)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
UserServiceDep = Annotated[UserService, Depends(get_user_service)]
FoodItemServiceDep = Annotated[FoodItemService, Depends(get_food_service)]
AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]
