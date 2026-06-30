"""Shared helpers for HTTP integration tests."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.features.user.repositories import UserRepository, UserRoleRepository
from app.models import SystemModule, UserModuleAccess
from app.shared.constants import ModuleAccessStatus, ModuleCode
from app.shared.security import hash_password


def auth_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


async def drop_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def seed_user_with_module(
    *,
    username: str,
    email: str,
    password: str,
    module_code: ModuleCode,
    grant_module: bool = True,
) -> int:
    """
    建立測試所需的角色、管理員、一般使用者，並可選擇直接授予模組權限。
    回傳 user_id。
    """
    async with AsyncSessionLocal() as session:
        role_repo = UserRoleRepository(session)

        user_role = await role_repo.get_by_name("user")
        if not user_role:
            user_role = await role_repo.create(
                {"name": "user", "display_name": "一般會員", "permissions": [], "is_default": True}
            )

        admin_role = await role_repo.get_by_name("admin")
        if not admin_role:
            admin_role = await role_repo.create(
                {"name": "admin", "display_name": "超級管理員", "permissions": ["all"], "is_default": False}
            )

        user_repo = UserRepository(session)

        admin_email = settings.PROJECT.init_admin.email
        if not await user_repo.get_by_email(admin_email):
            await user_repo.create(
                {
                    "username": settings.PROJECT.init_admin.username,
                    "email": admin_email,
                    "password_hash": hash_password(settings.PROJECT.init_admin.password),
                    "is_active": True,
                    "role_id": admin_role.id,
                }
            )

        user_exists = await user_repo.get_by_email(email)
        if not user_exists:
            user = await user_repo.create(
                {
                    "user_uuid": str(uuid4()),
                    "username": username,
                    "email": email,
                    "password_hash": hash_password(password),
                    "is_active": True,
                    "role_id": user_role.id,
                }
            )
            user_id = user.id
        else:
            user_id = user_exists.id

        # Ensure SystemModule exists
        result = await session.execute(select(SystemModule).where(SystemModule.code == module_code.value))
        module = result.scalars().first()
        if module is None:
            module = SystemModule(
                code=module_code.value,
                name=module_code.value,
                description=f"測試用 {module_code.value}",
                is_active=True,
            )
            session.add(module)
            await session.flush()

        if grant_module:
            exists = await session.execute(
                select(UserModuleAccess).where(
                    UserModuleAccess.user_id == user_id,
                    UserModuleAccess.module_id == module.id,
                )
            )
            if not exists.scalars().first():
                session.add(
                    UserModuleAccess(
                        user_id=user_id,
                        module_id=module.id,
                        status=ModuleAccessStatus.ACTIVE,
                    )
                )

        await session.commit()

    await engine.dispose()
    return user_id


async def seed_user_with_modules(
    *,
    username: str,
    email: str,
    password: str,
    module_codes: list[ModuleCode],
) -> int:
    """建立測試使用者並授予多個模組權限，回傳 user_id。"""
    user_id: int | None = None
    for module_code in module_codes:
        user_id = await seed_user_with_module(
            username=username,
            email=email,
            password=password,
            module_code=module_code,
            grant_module=True,
        )
    assert user_id is not None
    return user_id


def login(client: TestClient, *, username: str, password: str) -> str:
    resp = client.post(
        f"{settings.API_V1_STR}/auth/login",
        json={"username": username, "password": password, "turnstile_token": "dummy"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return body["data"]["access_token"]
