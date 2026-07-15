# tests/integration/service/test_user_service_integration.py
"""UserService 整合測試：真實 AsyncSession + Repository + Service（不經 HTTP）。"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserProfileRepository,
    UserRepository,
    UserRoleRepository,
)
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
        UserProfileRepository(session),
        SystemModuleRepository(session),
        UserModuleAccessRepository(session),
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
