from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.types import ConflictError, NotFoundError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.repositories.system_module_repo import SystemModuleRepository
from app.repositories.user_module_access_repo import UserModuleAccessRepository
from app.repositories.user_repo import UserRepository
from app.repositories.user_role_repo import UserRoleRepository
from app.schemas.admin_schema import SystemModuleCreate, SystemModuleUpdate
from app.services.admin_service import AdminService


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


def _make_service(session: AsyncSession) -> AdminService:
    return AdminService(
        system_module_repo=SystemModuleRepository(session),
        user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
        user_repo=UserRepository(session),  # 本檔測試用不到，但保持一致性
        role_repo=UserRoleRepository(session),  # 本檔測試用不到，但保持一致性
    )


@pytest.mark.asyncio
async def test_init_module_sets_is_active_true() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            service = _make_service(session)

            created = await service.init_module(SystemModuleCreate(code="diet_log", name="飲食紀錄"))

            assert created.code == "diet_log"
            assert created.is_active is True
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_init_module_conflict_when_code_exists() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            module_repo = SystemModuleRepository(session)
            await module_repo.create(
                {
                    "code": "diet_log",
                    "name": "飲食紀錄",
                    "description": None,
                    "is_active": True,
                }
            )

            service = _make_service(session)
            with pytest.raises(ConflictError, match="模組代碼 diet_log 已存在"):
                await service.init_module(SystemModuleCreate(code="diet_log", name="飲食紀錄"))
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_update_module_not_found() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            service = _make_service(session)
            with pytest.raises(NotFoundError, match="找不到該模組"):
                await service.update_module(999, SystemModuleUpdate(name="x"))
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_delete_module_success() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            service = _make_service(session)
            created = await service.init_module(SystemModuleCreate(code="workout_log", name="訓練紀錄"))
            assert created.id is not None

            assert await service.delete_module(created.id) is True
            assert await service.system_module_repo.get_by_id(created.id) is None
    finally:
        await _drop_schema()

