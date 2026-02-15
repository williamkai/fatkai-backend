# app/repositories/__init__.py
from .user_repo import UserRepository
from .user_role_repo import UserRoleRepository

__all__ = [
    "UserRepository",
    "UserRoleRepository",
]
