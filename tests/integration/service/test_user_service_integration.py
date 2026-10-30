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
from app.features.user.schemas.user_schema import UserProfileUpdate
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
        granted, _ = await _admin_service(session)._grant_module_access_uncommitted(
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


async def test_update_me_given_user_without_profile_will_create_profile(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """update_me：缺 Profile 的使用者（如 bootstrap Admin）首次 PATCH 時以 upsert 建立 Profile。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        result = await _user_service(session).update_me(
            credentials.user_id,
            UserProfileUpdate.model_validate({"nickname": "首次暱稱"}),
        )

    assert result.profile is not None
    assert result.profile.nickname == "首次暱稱"


async def test_lock_or_create_profile_given_existing_profile_will_return_it_without_insert_error(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """lock_or_create_profile：Profile 已存在時不重複建立、不觸發 unique 衝突，並保留既有欄位。"""
    credentials = await api_user_factory.create(nickname="既有暱稱")

    async with transactional_session_factory() as session:
        repo = UserRepository(session)
        first = await repo.lock_or_create_profile(credentials.user_id)
        second = await repo.lock_or_create_profile(credentials.user_id)

    assert first.id == second.id
    assert second.nickname == "既有暱稱"


async def test_lock_or_create_profile_given_unknown_user_will_raise_not_found(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """lock_or_create_profile：使用者不存在時拋 NotFoundError，不因 FK 失敗回 500。"""
    async with transactional_session_factory() as session:
        with pytest.raises(NotFoundError, match="使用者不存在"):
            await UserRepository(session).lock_or_create_profile(999_999)


async def test_update_me_given_stale_preferences_in_session_will_merge_latest_committed_value(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """update_me：Session 內已載入舊 preferences 時，仍以鎖定後重讀的最新值合併，不覆蓋他人寫入。"""
    credentials = await api_user_factory.create(nickname="偏好")

    async with transactional_session_factory() as stale_session:
        stale_user = await UserRepository(stale_session).get_with_profile_by_id(credentials.user_id)
        assert stale_user.profile is not None

        async with transactional_session_factory() as other_session:
            await _user_service(other_session).update_me(
                credentials.user_id,
                UserProfileUpdate.model_validate({"preferences": {"diet_log": {"search_keywords": ["雞胸肉"]}}}),
            )

        result = await _user_service(stale_session).update_me(
            credentials.user_id,
            UserProfileUpdate.model_validate({"preferences": {"note": {"tag_shortcuts": ["旅行"]}}}),
        )

    assert result.profile is not None
    preferences = result.profile.preferences
    assert preferences is not None
    assert preferences.diet_log is not None
    assert preferences.diet_log.search_keywords == ["雞胸肉"]
    assert preferences.note is not None
    assert preferences.note.tag_shortcuts == ["旅行"]


async def test_set_status_if_changed_given_same_transition_twice_will_change_only_once(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """條件式轉態：同一 PENDING→ACTIVE 只第一次回 True，且已載入的 row 會同步為最新狀態。"""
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


async def test_set_status_if_changed_given_clear_admin_note_will_drop_stale_revoke_note(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """REVOKED 重新轉為 ACTIVE 並 clear_admin_note=True 時，舊的「手動撤銷」備註必須清空。"""
    credentials = await api_user_factory.create(module_accesses={ModuleCode.DIET_LOG: ModuleAccessStatus.PENDING})

    async with transactional_session_factory() as session:
        module = await SystemModuleRepository(session).get_by_code(ModuleCode.DIET_LOG)
        assert module is not None
        repo = UserModuleAccessRepository(session)

        await repo.set_status_if_changed(
            credentials.user_id, module.id, ModuleAccessStatus.REVOKED, admin_note="管理員手動撤銷"
        )
        changed = await repo.set_status_if_changed(
            credentials.user_id, module.id, ModuleAccessStatus.ACTIVE, clear_admin_note=True
        )
        current = await repo.get_record(credentials.user_id, module.id)

    assert changed is True
    assert current is not None
    assert current.status == ModuleAccessStatus.ACTIVE.value
    assert current.admin_note is None
