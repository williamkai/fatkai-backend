from typing import Annotated
from fastapi import Depends

# 引入剛剛定義好的 Repo 依賴
from app.api.dependencies.repos import (
    get_user_repo,
    get_role_repo,
    get_food_item_repo
)
# 引入基礎依賴
from app.api.dependencies.core import get_token_service

# 引入型別
from app.repositories import UserRepository, UserRoleRepository, FoodItemRepository
from app.services import AuthService, UserService, FoodItemService
from app.services.token_service import TokenService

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
    repo: Annotated[FoodItemRepository, Depends(get_food_item_repo)]
) -> FoodItemService:
    return FoodItemService(repo=repo)