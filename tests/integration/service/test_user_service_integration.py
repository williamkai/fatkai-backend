# tests/integration/service/test_user_service_integration.py
"""UserService 整合測試：真實 AsyncSession + Repository + Service（不經 HTTP）。"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.admin_schema import ModuleAccessInput
from app.features.user.services import AdminService
from app.features.user.services.user_service import UserService
from app.shared.constants import ModuleAccessStatus, ModuleCode
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


def _user_service(session: AsyncSession) -> UserService:
    """以單一 AsyncSession 建立與正式環境相同的 UserService 依賴。"""
    return UserService(
        session,
        UserRepository(session),
        UserRoleRepository(session),
        SystemModuleRepository(session),
        UserModuleAccessRepository(session),
    )


def _admin_service(session: AsyncSession) -> AdminService:
    """以單一 AsyncSession 建立 Module grant 所需的 AdminService。"""
    return AdminService(
        session,
        SystemModuleRepository(session),
        UserModuleAccessRepository(session),
        UserRepository(session),
        UserRoleRepository(session),
    )


async def test_get_me_given_factory_user_will_return_user_read_with_email(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """get_me：資料庫已有 User 時，回傳 UserRead 且識別資料一致。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        result = await _user_service(session).get_me(credentials.user_id)

    assert result.email == credentials.email
    assert result.username == credentials.username


async def test_get_me_given_unknown_id_will_raise_not_found(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """get_me：不存在的 user_id 時 Repository 拋 NotFoundError。"""
    async with transactional_session_factory() as session:
        with pytest.raises(NotFoundError, match="使用者不存在"):
            await _user_service(session).get_me(999_999)


async def test_apply_module_given_diet_log_will_create_pending_record(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """apply_module：申請 DIET_LOG 後，結果與新 Session 重讀狀態皆為 PENDING。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        result = await _user_service(session).apply_module(credentials.user_id, ModuleCode.DIET_LOG)

    assert result.status == ModuleAccessStatus.PENDING
    assert result.detail == "申請已送出"

    async with transactional_session_factory() as session:
        module = await SystemModuleRepository(session).get_by_code(ModuleCode.DIET_LOG)
        assert module is not None
        record = await UserModuleAccessRepository(session).get_record(credentials.user_id, module.id)

    assert record is not None
    assert record.status == ModuleAccessStatus.PENDING.value


async def test_reapply_module_given_admin_grant_after_stale_read_will_keep_active(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """舊狀態的重新申請不得覆寫後續已提交的 Admin grant。"""
    credentials = await api_user_factory.create(module_accesses={ModuleCode.DIET_LOG: ModuleAccessStatus.REJECTED})

    async with transactional_session_factory() as session:
        module = await SystemModuleRepository(session).get_by_code(ModuleCode.DIET_LOG)
        assert module is not None
        stale_record = await UserModuleAccessRepository(session).get_record(credentials.user_id, module.id)
        assert stale_record is not None
        stale_status = ModuleAccessStatus(stale_record.status)

    async with transactional_session_factory() as session:
        granted, _ = await _admin_service(session).grant_module_access_uncommitted(
            credentials.user_id,
            ModuleAccessInput(module_code=ModuleCode.DIET_LOG),
        )
        await session.commit()
        assert granted.status == ModuleAccessStatus.ACTIVE

    async with transactional_session_factory() as session:
        repo = UserModuleAccessRepository(session)
        reapplied = await repo.reapply_if_status_unchanged(
            user_id=credentials.user_id,
            module_id=module.id,
            expected_status=stale_status,
        )
        current = await repo.get_record(credentials.user_id, module.id)

    assert reapplied is False
    assert current is not None
    assert current.status == ModuleAccessStatus.ACTIVE.value


async def test_set_status_if_changed_given_same_transition_twice_will_change_only_once(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """條件式轉態：同一 PENDING→ACTIVE 只第一次回 True，且已載入的 row 會同步為最新狀態（L-005）。"""
    credentials = await api_user_factory.create(module_accesses={ModuleCode.DIET_LOG: ModuleAccessStatus.PENDING})

    async with transactional_session_factory() as session:
        module = await SystemModuleRepository(session).get_by_code(ModuleCode.DIET_LOG)
        assert module is not None
        repo = UserModuleAccessRepository(session)
        loaded = await repo.get_record(credentials.user_id, module.id)
        assert loaded is not None

        first = await repo.set_status_if_changed(credentials.user_id, module.id, ModuleAccessStatus.ACTIVE)
        second = await repo.set_status_if_changed(credentials.user_id, module.id, ModuleAccessStatus.ACTIVE)
        current = await repo.get_record(credentials.user_id, module.id)

    assert (first, second) == (True, False)
    assert current is not None
    assert current.status == ModuleAccessStatus.ACTIVE.value
