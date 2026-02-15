# app/api/dependencies/repos.py
from typing import Annotated
from fastapi import Depends
from app.api.dependencies.core import DBSessionDep
from app.repositories import FoodItemRepository, UserRepository, UserRoleRepository

# 定義 Repo 依賴別名 (內部使用，或者極少數情況 API 需要直接讀 DB 時用)
def get_user_repo(db: DBSessionDep) -> UserRepository:
    return UserRepository(db=db)

def get_role_repo(db: DBSessionDep) -> UserRoleRepository:
    return UserRoleRepository(db=db)

def get_food_item_repo(db: DBSessionDep) -> FoodItemRepository:
    return FoodItemRepository(db=db)