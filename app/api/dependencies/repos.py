# app/api/dependencies/repos.py
from app.api.dependencies.core import DBSessionDep
from app.repositories import (
    FoodItemRepository,
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)


# 定義 Repo 依賴別名 (內部使用，或者極少數情況 API 需要直接讀 DB 時用)
def get_user_repo(db: DBSessionDep) -> UserRepository:
    return UserRepository(db)

def get_role_repo(db: DBSessionDep) -> UserRoleRepository:
    return UserRoleRepository(db)

def get_food_item_repo(db: DBSessionDep) -> FoodItemRepository:
    return FoodItemRepository(db)

def get_user_module_access_repo(db: DBSessionDep)->UserModuleAccessRepository:
    return UserModuleAccessRepository(db)

def get_system_module_repo(db: DBSessionDep)->SystemModuleRepository:
    return SystemModuleRepository(db)
