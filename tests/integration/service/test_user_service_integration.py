# tests/integration/service/test_user_service_integration.py
"""UserService 整合測試：真實 AsyncSession + Repository + Service（不經 HTTP）。"""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserProfileRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.services.user_service import UserService
from app.models import SystemModule
from app.shared.constants import ModuleAccessStatus, ModuleCode
from app.shared.security import hash_password


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


async def _drop_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


def _user_service(session: AsyncSession) -> UserService:
    """以單一 AsyncSession 建立與正式環境相同的 UserService 依賴。"""
    return UserService(
        session,
        UserRepository(session),
        UserRoleRepository(session),
        UserProfileRepository(session),
        SystemModuleRepository(session),
        UserModuleAccessRepository(session),
    )


async def _ensure_user_role(session: AsyncSession) -> int:
    """確保存在 `user` 角色，回傳 role_id。"""
    role_repo = UserRoleRepository(session)
    role = await role_repo.get_by_name("user")
    if not role:
        role = await role_repo.create(
            {
                "name": "user",
                "display_name": "一般會員",
                "permissions": [],
                "is_default": True,
            }
        )
        await session.flush()
    return role.id


async def _create_user(session: AsyncSession, *, email: str, username: str) -> int:
    """建立一般會員並 commit 前回傳 user_id（由呼叫端 commit）。"""
    role_id = await _ensure_user_role(session)
    user_repo = UserRepository(session)
    user = await user_repo.create(
        {
            "user_uuid": str(uuid4()),
            "username": username,
            "email": email,
            "password_hash": hash_password("integration-test-password"),
            "is_active": True,
            "role_id": role_id,
        }
    )
    await session.flush()
    return user.id


async def _ensure_system_module(session: AsyncSession, code: ModuleCode, name: str) -> None:
    """若無該模組則插入一筆啟用中的系統模組。"""
    stmt = select(SystemModule).where(SystemModule.code == code)
    res = await session.execute(stmt)
    if res.scalars().first() is None:
        session.add(
            SystemModule(
                code=code,
                name=name,
                description="integration test",
                is_active=True,
            )
        )
        await session.flush()


@pytest.mark.asyncio
async def test_get_me_given_seeded_user_will_return_user_read_with_email() -> None:
    """get_me：資料庫已有使用者時，回傳 UserRead 且 email 一致。"""
    if settings.MODE != "testing":
        pytest.skip("integration 僅在 MODE=testing 執行")

    suffix = uuid4().hex[:10]
    email = f"svc_int_{suffix}@example.com"
    username = f"svc_int_{suffix}"

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            user_id = await _create_user(session, email=email, username=username)
            await session.commit()

        async with AsyncSessionLocal() as session:
            svc = _user_service(session)
            out = await svc.get_me(user_id)

        assert out.email == email
        assert out.username == username
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_get_me_given_unknown_id_will_raise_not_found() -> None:
    """get_me：不存在的 user_id 時 Repository 拋 NotFoundError。"""
    if settings.MODE != "testing":
        pytest.skip("integration 僅在 MODE=testing 執行")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            await _ensure_user_role(session)
            await session.commit()

        async with AsyncSessionLocal() as session:
            svc = _user_service(session)
            with pytest.raises(NotFoundError, match="使用者不存在"):
                await svc.get_me(999_999)
    finally:
        await _drop_schema()


def test_apply_module_given_diet_log_will_create_pending_integration() -> None:
    """apply_module：種子使用者與 DIET_LOG 模組後，申請結果為 PENDING 且寫入 DB。"""
    if settings.MODE != "testing":
        pytest.skip("integration 僅在 MODE=testing 執行")

    suffix = uuid4().hex[:10]
    email = f"svc_mod_{suffix}@example.com"
    username = f"svc_mod_{suffix}"

    async def _run() -> None:
        await _create_schema()
        try:
            async with AsyncSessionLocal() as session:
                user_id = await _create_user(session, email=email, username=username)
                await _ensure_system_module(session, ModuleCode.DIET_LOG, "飲食紀錄")
                await session.commit()

            async with AsyncSessionLocal() as session:
                svc = _user_service(session)
                result = await svc.apply_module(user_id, ModuleCode.DIET_LOG)

            assert result.status == ModuleAccessStatus.PENDING
            assert "申請" in result.detail

            async with AsyncSessionLocal() as session:
                umar = UserModuleAccessRepository(session)
                mod_repo = SystemModuleRepository(session)
                mod = await mod_repo.get_by_code(ModuleCode.DIET_LOG)
                assert mod is not None
                rec = await umar.get_record(user_id, mod.id)
                assert rec is not None
                assert rec.status == ModuleAccessStatus.PENDING.value
        finally:
            await _drop_schema()

    asyncio.run(_run())
