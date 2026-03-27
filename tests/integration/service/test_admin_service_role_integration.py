from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import RoleName
from app.core.exceptions.types import BusinessError, ConflictError
from app.database.base import Base
from app.database.postgres import engine
from app.repositories.system_module_repo import SystemModuleRepository
from app.repositories.user_module_access_repo import UserModuleAccessRepository
from app.repositories.user_repo import UserRepository
from app.repositories.user_role_repo import UserRoleRepository
from app.schemas.admin_schema import UserRoleCreate, UserRoleUpdate
from app.services.admin_service import AdminService


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


def _make_admin_service(
    session: AsyncSession,
    *,
    system_module_repo,
    user_module_access_repo,
) -> AdminService:
    return AdminService(
        system_module_repo=system_module_repo,
        user_module_access_repo=user_module_access_repo,
        user_repo=UserRepository(session),  # 角色測試用不到，但用真實 repo 保持建構一致
        role_repo=UserRoleRepository(session),
    )


@pytest.mark.asyncio
async def test_admin_create_role_success() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        # 用 AsyncSessionLocal 建立 session（保持與其他 integration 測試同策略）
        from app.database.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            service = _make_admin_service(
                session,
                system_module_repo=AsyncMock(spec=SystemModuleRepository),
                user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
            )

            result = await service.create_role(UserRoleCreate(name="editor", display_name="編輯者", permissions=[]))
            assert result.name == "editor"
            assert result.display_name == "編輯者"
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_admin_create_role_conflict_when_name_exists() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        from app.database.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            # 先建立既有角色
            role_repo = UserRoleRepository(session)
            await role_repo.create(
                {
                    "name": "editor",
                    "display_name": "編輯者",
                    "permissions": [],
                    "is_default": False,
                }
            )

            service = _make_admin_service(
                session,
                system_module_repo=AsyncMock(spec=SystemModuleRepository),
                user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
            )

            with pytest.raises(ConflictError, match="角色代碼 editor 已存在"):
                await service.create_role(UserRoleCreate(name="editor", display_name="編輯者", permissions=[]))
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_admin_update_role_success() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        from app.database.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            role_repo = UserRoleRepository(session)
            created = await role_repo.create(
                {
                    "name": "editor",
                    "display_name": "編輯者",
                    "permissions": [],
                    "is_default": False,
                }
            )

            service = _make_admin_service(
                session,
                system_module_repo=AsyncMock(spec=SystemModuleRepository),
                user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
            )

            updated = await service.update_role(created.id, UserRoleUpdate(display_name="進階編輯者"))
            assert updated.id == created.id
            assert updated.display_name == "進階編輯者"
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_admin_update_role_admin_cannot_remove_all_permission() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        from app.database.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            role_repo = UserRoleRepository(session)
            admin_role = await role_repo.create(
                {
                    "name": RoleName.ADMIN.value,
                    "display_name": "管理員",
                    "permissions": ["all"],
                    "is_default": False,
                }
            )

            service = _make_admin_service(
                session,
                system_module_repo=AsyncMock(spec=SystemModuleRepository),
                user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
            )

            with pytest.raises(BusinessError, match="無法移除超級管理員的權限"):
                await service.update_role(admin_role.id, UserRoleUpdate(permissions=["read_only"]))
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_admin_update_role_admin_all_permission_allowed() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        from app.database.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            role_repo = UserRoleRepository(session)
            admin_role = await role_repo.create(
                {
                    "name": RoleName.ADMIN.value,
                    "display_name": "管理員",
                    "permissions": ["all"],
                    "is_default": False,
                }
            )

            service = _make_admin_service(
                session,
                system_module_repo=AsyncMock(spec=SystemModuleRepository),
                user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
            )

            updated = await service.update_role(
                admin_role.id,
                UserRoleUpdate(permissions=["all", "extra"]),
            )
            assert updated.permissions == ["all", "extra"]
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_admin_delete_role_success_and_delete_from_db() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        from app.database.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            role_repo = UserRoleRepository(session)
            created = await role_repo.create(
                {
                    "name": "editor",
                    "display_name": "編輯者",
                    "permissions": [],
                    "is_default": False,
                }
            )

            service = _make_admin_service(
                session,
                system_module_repo=AsyncMock(spec=SystemModuleRepository),
                user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
            )

            assert await service.delete_role(created.id) is True
            assert await role_repo.get_by_id(created.id) is None
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_admin_delete_role_admin_forbidden() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        from app.database.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            role_repo = UserRoleRepository(session)
            admin_role = await role_repo.create(
                {
                    "name": RoleName.ADMIN.value,
                    "display_name": "管理員",
                    "permissions": ["all"],
                    "is_default": False,
                }
            )

            service = _make_admin_service(
                session,
                system_module_repo=AsyncMock(spec=SystemModuleRepository),
                user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
            )

            with pytest.raises(BusinessError, match="無法刪除系統預設管理員角色"):
                await service.delete_role(admin_role.id)
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_admin_delete_role_default_role_forbidden() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        from app.database.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            role_repo = UserRoleRepository(session)
            default_role = await role_repo.create(
                {
                    "name": RoleName.USER.value,
                    "display_name": "一般會員",
                    "permissions": [],
                    "is_default": True,
                }
            )

            service = _make_admin_service(
                session,
                system_module_repo=AsyncMock(spec=SystemModuleRepository),
                user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
            )

            with pytest.raises(BusinessError, match="無法刪除系統預設會員角色"):
                await service.delete_role(default_role.id)
    finally:
        await _drop_schema()

