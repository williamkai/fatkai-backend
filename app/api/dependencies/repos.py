from typing import Annotated
from fastapi import Depends
from app.api.dependencies.core import DBSessionDep
from app.repositories import UserRepository, UserRoleRepository, FoodItemRepository

def get_user_repo(db: DBSessionDep) -> UserRepository:
    return UserRepository(db=db)

def get_role_repo(db: DBSessionDep) -> UserRoleRepository:
    return UserRoleRepository(db=db)

def get_food_item_repo(db: DBSessionDep) -> FoodItemRepository:
    return FoodItemRepository(db=db)