# tests/services/test_user_service.py
"""UserService 單元測試（Repository 以 mock、ORM 以 SimpleNamespace 模擬）。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from app.core.exceptions.types import NotFoundError
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserProfileRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.user_schema import UserProfileUpdate
from app.features.user.services import UserService
from app.shared.constants import ModuleAccessStatus, ModuleCode, RoleName

_TEST_USER_UUID = UUID("00000000-0000-0000-0000-000000000001")


def _user_read_source() -> SimpleNamespace:
    """可供 UserRead.model_validate 使用的最小假 ORM 屬性集合。"""
    return SimpleNamespace(
        user_uuid=_TEST_USER_UUID,
        username="kai",
        email="kai@example.com",
        is_active=True,
        role_name=RoleName.USER,
        active_modules=[],
        profile=None,
    )


def _svc(
    mock_db: AsyncMock,
    *,
    user_repo: AsyncMock | None = None,
    system_module_repo: AsyncMock | None = None,
    user_module_access_repo: AsyncMock | None = None,
) -> UserService:
    """建立 UserService，未傳入之 Repository 以預設 AsyncMock(spec=...) 補齊。"""
    return UserService(
        mock_db,
        user_repo or AsyncMock(spec=UserRepository),
        AsyncMock(spec=UserRoleRepository),
        AsyncMock(spec=UserProfileRepository),
        system_module_repo or AsyncMock(spec=SystemModuleRepository),
        user_module_access_repo or AsyncMock(spec=UserModuleAccessRepository),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_me_given_unknown_user_id_will_raise_not_found_error(mock_db: AsyncMock) -> None:
    """get_me：get_full_by_id 無資料時拋 NotFoundError。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(side_effect=NotFoundError(message="使用者不存在"))
    svc = _svc(mock_db, user_repo=user_repo)

    with pytest.raises(NotFoundError, match="使用者不存在"):
        await svc.get_me(999)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_me_given_existing_user_will_return_user_read(mock_db: AsyncMock) -> None:
    """get_me：有使用者時回傳 UserRead。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=_user_read_source())
    svc = _svc(mock_db, user_repo=user_repo)

    out = await svc.get_me(1)
    assert out.email == "kai@example.com"
    assert out.user_uuid == _TEST_USER_UUID


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_me_given_patch_will_commit_and_return_user_read(mock_db: AsyncMock) -> None:
    """update_me：合併 profile 更新、commit，並回傳 UserRead。"""
    mock_db.commit = AsyncMock()
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.update_profile = AsyncMock(return_value=_user_read_source())
    svc = _svc(mock_db, user_repo=user_repo)

    body = UserProfileUpdate.model_validate({"nickname": "新暱稱"})
    out = await svc.update_me(1, body)

    user_repo.update_profile.assert_awaited_once()
    mock_db.commit.assert_awaited_once()
    assert out.email == "kai@example.com"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_me_given_target_weight_kg_will_pass_to_update_profile(mock_db: AsyncMock) -> None:
    """update_me：target_weight_kg 會寫入 profile_data 並 commit。"""
    mock_db.commit = AsyncMock()
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.update_profile = AsyncMock(return_value=_user_read_source())
    svc = _svc(mock_db, user_repo=user_repo)

    body = UserProfileUpdate.model_validate({"target_weight_kg": 72.5})
    await svc.update_me(1, body)

    user_repo.update_profile.assert_awaited_once_with(
        user_id=1,
        profile_data={"target_weight_kg": 72.5},
    )
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
def test_user_profile_update_given_target_weight_below_min_will_raise_validation_error() -> None:
    """UserProfileUpdate：target_weight_kg 低於 20 時驗證失敗。"""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate({"target_weight_kg": 10})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_available_modules_given_user_and_modules_will_merge_status(mock_db: AsyncMock) -> None:
    """get_available_modules：合併系統模組與使用者申請狀態；未申請者為 none。"""
    mod_diet = SimpleNamespace(code=ModuleCode.DIET_LOG.value, name="飲食", description="d")
    mod_note = SimpleNamespace(code=ModuleCode.NOTE.value, name="筆記", description="n")
    access = SimpleNamespace(
        module=SimpleNamespace(code=ModuleCode.DIET_LOG.value),
        status=ModuleAccessStatus.ACTIVE.value,
    )
    user = SimpleNamespace(module_access=[access])

    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_module_access_by_id = AsyncMock(return_value=user)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_all_active = AsyncMock(return_value=[mod_diet, mod_note])

    svc = _svc(mock_db, user_repo=user_repo, system_module_repo=system_module_repo)

    rows = await svc.get_available_modules(1)
    by_code = {r.code: r.current_status for r in rows}
    assert by_code[ModuleCode.DIET_LOG.value] == ModuleAccessStatus.ACTIVE
    assert by_code[ModuleCode.NOTE.value] == "none"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_available_modules_skips_access_when_module_is_none(mock_db: AsyncMock) -> None:
    """get_available_modules：module_access 中 module 為 None 的項目不列入 access_map。"""
    mod_only = SimpleNamespace(code=ModuleCode.DIET_LOG.value, name="飲食", description="d")
    broken = SimpleNamespace(module=None, status=ModuleAccessStatus.ACTIVE.value)
    user = SimpleNamespace(module_access=[broken])

    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_module_access_by_id = AsyncMock(return_value=user)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_all_active = AsyncMock(return_value=[mod_only])

    svc = _svc(mock_db, user_repo=user_repo, system_module_repo=system_module_repo)

    rows = await svc.get_available_modules(1)
    assert len(rows) == 1
    assert rows[0].current_status == "none"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_module_not_found_will_raise_not_found(mock_db: AsyncMock) -> None:
    """apply_module：get_by_code 回傳 None 時拋 NotFoundError。"""
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=None)
    svc = _svc(mock_db, system_module_repo=system_module_repo)

    with pytest.raises(NotFoundError, match="該模組不存在或未開放申請"):
        await svc.apply_module(1, ModuleCode.DIET_LOG)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_no_existing_record_will_create_pending(mock_db: AsyncMock) -> None:
    """apply_module：尚無申請紀錄時 create 為 PENDING 並 commit。"""
    mock_db.commit = AsyncMock()
    module = SimpleNamespace(id=10, is_active=True, code=ModuleCode.DIET_LOG)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(return_value=None)
    svc = _svc(mock_db, system_module_repo=system_module_repo, user_module_access_repo=umar)

    result = await svc.apply_module(1, ModuleCode.DIET_LOG)

    umar.create.assert_awaited_once()
    mock_db.commit.assert_awaited_once()
    assert result.status == ModuleAccessStatus.PENDING
    assert "申請已送出" in result.detail


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_active_status_will_return_without_mutation(mock_db: AsyncMock) -> None:
    """apply_module：已是 ACTIVE 時不寫入、不 commit，回傳提示。"""
    module = SimpleNamespace(id=10, is_active=True, code=ModuleCode.DIET_LOG)
    existing = SimpleNamespace(id=99, status=ModuleAccessStatus.ACTIVE)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(return_value=existing)
    svc = _svc(mock_db, system_module_repo=system_module_repo, user_module_access_repo=umar)

    result = await svc.apply_module(1, ModuleCode.DIET_LOG)

    umar.create.assert_not_awaited()
    umar.update.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    assert result.status == ModuleAccessStatus.ACTIVE
    assert "無需重複申請" in result.detail


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_pending_status_will_return_without_mutation(mock_db: AsyncMock) -> None:
    """apply_module：審核中（PENDING）時不寫入、不 commit。"""
    module = SimpleNamespace(id=10, is_active=True, code=ModuleCode.DIET_LOG)
    existing = SimpleNamespace(id=99, status=ModuleAccessStatus.PENDING)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(return_value=existing)
    svc = _svc(mock_db, system_module_repo=system_module_repo, user_module_access_repo=umar)

    result = await svc.apply_module(1, ModuleCode.DIET_LOG)

    umar.create.assert_not_awaited()
    umar.update.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    assert result.status == ModuleAccessStatus.PENDING
    assert "審核中" in result.detail


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_rejected_will_reapply_as_pending(mock_db: AsyncMock) -> None:
    """apply_module：曾遭 REJECTED 時改為 PENDING、清除 admin_note 並 commit。"""
    mock_db.commit = AsyncMock()
    module = SimpleNamespace(id=10, is_active=True, code=ModuleCode.DIET_LOG)
    existing = SimpleNamespace(id=88, status=ModuleAccessStatus.REJECTED)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(return_value=existing)
    umar.update = AsyncMock()
    svc = _svc(mock_db, system_module_repo=system_module_repo, user_module_access_repo=umar)

    result = await svc.apply_module(1, ModuleCode.DIET_LOG)

    umar.create.assert_not_awaited()
    umar.update.assert_awaited_once_with(
        88,
        {"status": ModuleAccessStatus.PENDING, "admin_note": None},
    )
    mock_db.commit.assert_awaited_once()
    assert result.status == ModuleAccessStatus.PENDING
    assert "重新送出" in result.detail


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_inactive_module_will_raise_not_found(mock_db: AsyncMock) -> None:
    """apply_module：模組存在但 is_active=False 時拋 NotFoundError。"""
    module = SimpleNamespace(id=10, is_active=False, code=ModuleCode.DIET_LOG)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    svc = _svc(mock_db, system_module_repo=system_module_repo)

    with pytest.raises(NotFoundError, match="該模組不存在或未開放申請"):
        await svc.apply_module(1, ModuleCode.DIET_LOG)
