from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import ModuleAccessStatus, RoleName
from app.core.exceptions.types import NotFoundError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import SystemModule, User, UserModuleAccess, UserRole
from app.repositories.system_module_repo import SystemModuleRepository
from app.repositories.user_module_access_repo import UserModuleAccessRepository
from app.repositories.user_repo import UserRepository
from app.repositories.user_role_repo import UserRoleRepository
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
        user_module_access_repo=UserModuleAccessRepository(session),
        user_repo=UserRepository(session),
        role_repo=UserRoleRepository(session),
    )


async def _make_role_and_user(session: AsyncSession, *, role_name: str, user_id: int) -> User:
    uuid_hex = f"{user_id:032x}"
    user_uuid = f"{uuid_hex[:8]}-{uuid_hex[8:12]}-{uuid_hex[12:16]}-{uuid_hex[16:20]}-{uuid_hex[20:]}"
    role = UserRole(
        name=role_name,
        display_name="測試角色",
        is_default=True,
        permissions=[],
    )
    session.add(role)
    await session.flush()

    user = User(
        user_uuid=user_uuid,
        email=f"user{user_id}@example.com",
        username=f"user{user_id}",
        password_hash="hashed",
        is_active=True,
        role_id=role.id,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    session.add(user)
    await session.flush()
    return user


async def _create_system_module(session: AsyncSession, *, code: str, name: str = "測試模組") -> SystemModule:
    repo = SystemModuleRepository(session)
    return await repo.create({"code": code, "name": name, "description": None, "is_active": True})


@pytest.mark.asyncio
async def test_grant_module_access_no_existing_record_creates_active_record() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            service = _make_service(session)
            user = await _make_role_and_user(session, role_name=RoleName.USER.value, user_id=1)
            module = await _create_system_module(session, code="diet_log")

            created = await service.grant_module_access(user.id, module.code)
            assert created.user_id == user.id
            assert created.module_id == module.id
            assert created.status == ModuleAccessStatus.ACTIVE

            count_stmt = select(func.count()).select_from(UserModuleAccess).where(UserModuleAccess.user_id == user.id)
            result = await session.execute(count_stmt)
            assert int(result.scalar() or 0) == 1
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_grant_module_access_existing_pending_record_updates_status_to_active() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            service = _make_service(session)
            user = await _make_role_and_user(session, role_name=RoleName.USER.value, user_id=2)
            module = await _create_system_module(session, code="diet_log")

            access_repo = UserModuleAccessRepository(session)
            existing = await access_repo.create(
                {
                    "user_id": user.id,
                    "module_id": module.id,
                    "status": ModuleAccessStatus.PENDING,
                    "admin_note": None,
                }
            )
            assert existing.status == ModuleAccessStatus.PENDING

            updated = await service.grant_module_access(user.id, module.code)
            assert updated.id == existing.id
            assert updated.status == ModuleAccessStatus.ACTIVE
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_revoke_module_access_existing_active_record_updates_status_to_revoked_and_sets_admin_note() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            service = _make_service(session)
            user = await _make_role_and_user(session, role_name=RoleName.USER.value, user_id=3)
            module = await _create_system_module(session, code="diet_log")

            access_repo = UserModuleAccessRepository(session)
            existing = await access_repo.create(
                {
                    "user_id": user.id,
                    "module_id": module.id,
                    "status": ModuleAccessStatus.ACTIVE,
                    "admin_note": None,
                }
            )

            revoked = await service.revoke_module_access(user.id, module.code)
            assert revoked.id == existing.id
            assert revoked.status == ModuleAccessStatus.REVOKED
            assert revoked.admin_note == "管理員手動撤銷"
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_revoke_module_access_missing_access_record_raises_not_found_error() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            service = _make_service(session)
            user = await _make_role_and_user(session, role_name=RoleName.USER.value, user_id=4)
            await _create_system_module(session, code="diet_log")

            with pytest.raises(NotFoundError, match="該使用者原本就沒有此模組權限"):
                await service.revoke_module_access(user.id, "diet_log")
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_search_access_records_module_code_filter_returns_only_matching_records() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            service = _make_service(session)
            user = await _make_role_and_user(session, role_name=RoleName.USER.value, user_id=5)

            module_a = await _create_system_module(session, code="diet_log", name="飲食紀錄")
            module_b = await _create_system_module(session, code="EXERCISE_LIB", name="運動庫")

            access_repo = UserModuleAccessRepository(session)
            await access_repo.create(
                {
                    "user_id": user.id,
                    "module_id": module_a.id,
                    "status": ModuleAccessStatus.ACTIVE,
                    "admin_note": None,
                }
            )
            await access_repo.create(
                {
                    "user_id": user.id,
                    "module_id": module_b.id,
                    "status": ModuleAccessStatus.REJECTED,
                    "admin_note": None,
                }
            )

            result = await service.search_access_records(
                keyword=None,
                module_code=module_a.code,
                status=None,
                page=1,
                per_page=20,
            )
            assert result["total"] == 1
            assert len(result["items"]) == 1
    finally:
        await _drop_schema()

