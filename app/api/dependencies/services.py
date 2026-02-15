# app/api/dependencies/services.py
from functools import lru_cache
from typing import Annotated
from fastapi import Depends

# 1. 引入下層 (Repos)
from app.api.dependencies.repos import get_food_item_repo, get_role_repo, get_user_repo

# 2. 引入實作類別
from app.services import AuthService, FoodItemService, UserService, TokenService
from app.repositories import FoodItemRepository, UserRepository, UserRoleRepository

# --- 純工具 Service (不依賴 Repo 的) ---
@lru_cache
def get_token_service() -> TokenService:
    return TokenService()

# --- 業務 Logic Service (依賴 Repo 的) ---
def get_auth_service(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    token_service: Annotated[TokenService, Depends(get_token_service)]
) -> AuthService:
    return AuthService(user_repo=user_repo, token_service=token_service)

def get_user_service(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    role_repo: Annotated[UserRoleRepository, Depends(get_role_repo)],
) -> UserService:
    return UserService(user_repo=user_repo, role_repo=role_repo)

def get_food_item_service(
    food_item_repo: Annotated[FoodItemRepository, Depends(get_food_item_repo)]
) -> FoodItemService:
    return FoodItemService(food_item_repo=food_item_repo)

# --- 🔥 出口區 (Type Aliases) ---
# Router 只要引入這些就好
TokenServiceDep = Annotated[TokenService, Depends(get_token_service)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
UserServiceDep = Annotated[UserService, Depends(get_user_service)]
FoodItemServiceDep = Annotated[FoodItemService, Depends(get_food_item_service)]