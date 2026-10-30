from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.types import EpochSyncError, NotFoundError
from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.schemas.admin_schema import (
    ModuleAccessBulkGrantInput,
    ModuleAccessInput,
    UserUpdateAdmin,
)
from app.features.user.services.admin_service import AdminService
from app.shared.constants import ModuleAccessStatus, ModuleCode
from app.use_cases.admin import AdminPermissionChangeUseCase

_FIXED_DT = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


def _fake_user_read_admin(**overrides: object) -> SimpleNamespace:
    base: dict[str, object] = {
        "id": 1,
        "user_uuid": "550e8400-e29b-41d4-a716-446655440000",
        "username": "admin_user",
        "email": "admin_user@example.com",
        "is_active": True,
        "created_at": _FIXED_DT,
        "role_id": 2,
        "role_name": "user",
        "profile": None,
        "module_access": [],
    }
    return SimpleNamespace(**{**base, **overrides})


def _fake_module_access_row(**overrides: object) -> SimpleNamespace:
    base: dict[str, object] = {
        "id": 100,
        "user_id": 1,
        "module_id": 10,
        "status": ModuleAccessStatus.ACTIVE,
        "admin_note": None,
        "created_at": _FIXED_DT,
        "updated_at": _FIXED_DT,
        "module_code": ModuleCode.DIET_LOG.value,
        "module_name": "飲食",
        "username": "u1",
        "email": "u1@example.com",
    }
    return SimpleNamespace(**{**base, **overrides})


def _use_case(
    *,
    session: AsyncMock | None = None,
    admin_service: AsyncMock | None = None,
    permission_epoch_service: AsyncMock | None = None,
) -> AdminPermissionChangeUseCase:
    return AdminPermissionChangeUseCase(
        session=session if session is not None else AsyncMock(spec=AsyncSession),
        admin_service=admin_service if admin_service is not None else AsyncMock(spec=AdminService),
        permission_epoch_service=(
            permission_epoch_service if permission_epoch_service is not None else AsyncMock(spec=PermissionEpochService)
        ),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_given_new_epoch_will_prepublish_before_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    user = _fake_user_read_admin(is_active=False)
    admin_service = AsyncMock(spec=AdminService)
    admin_service._update_user_status_uncommitted = AsyncMock(return_value=(user, 5))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(return_value=None)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.update_user_status(1, UserUpdateAdmin.model_validate({"is_active": False}))

    assert result.is_active is False
    epoch_service.prepublish_epoch.assert_awaited_once_with(1, 5)
    epoch_service.repair_epoch.assert_awaited_once_with(1, 5)
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_given_existing_epoch_will_repair_redis_and_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    row = _fake_module_access_row()
    admin_service = AsyncMock(spec=AdminService)
    admin_service._grant_module_access_uncommitted = AsyncMock(return_value=(row, 2))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(return_value=None)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.grant_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    assert result.module_id == 10
    epoch_service.prepublish_epoch.assert_awaited_once_with(1, 2)
    epoch_service.repair_epoch.assert_awaited_once_with(1, 2)
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_given_repair_failure_will_raise_after_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    row = _fake_module_access_row(status=ModuleAccessStatus.REVOKED)
    admin_service = AsyncMock(spec=AdminService)
    admin_service._revoke_module_access_uncommitted = AsyncMock(return_value=(row, 3))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(side_effect=EpochSyncError())
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    with pytest.raises(EpochSyncError):
        await use_case.revoke_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    session.commit.assert_awaited_once()
    epoch_service.repair_epoch.assert_awaited_once_with(1, 3)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_given_prepublish_failure_will_not_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    row = _fake_module_access_row(status=ModuleAccessStatus.REVOKED)
    admin_service = AsyncMock(spec=AdminService)
    admin_service._revoke_module_access_uncommitted = AsyncMock(return_value=(row, 3))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(side_effect=EpochSyncError())
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    with pytest.raises(EpochSyncError):
        await use_case.revoke_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_mixed_users_will_count_correctly() -> None:
    """user 1 已經是 active（grant_module_access_uncommitted no-op 回傳 new_epoch=None），user 2／3 是新開通。

    was_active 改由 new_epoch is None 推導，不再額外呼叫 get_user_access_records
    重查一次（該方法對已是 ACTIVE 的 no-op 路徑固定回傳 new_epoch=None，其餘路徑恆回傳 int，
    語意等價於「原本沒查詢」時期的判斷結果，見 admin_permission_change_use_case.py 對應註解）。
    """
    session = AsyncMock(spec=AsyncSession)
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[1, 2, 3])

    def _grant_uncommitted(user_id: int, obj_in: ModuleAccessInput) -> tuple[SimpleNamespace, int | None]:  # noqa: ARG001
        if user_id == 1:
            return _fake_module_access_row(user_id=1), None
        return _fake_module_access_row(user_id=user_id), user_id + 10

    admin_service._grant_module_access_uncommitted = AsyncMock(side_effect=_grant_uncommitted)
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(return_value=None)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.grant_module_access_bulk(
        ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[1, 2, 3])
    )

    assert result.total_user_count == 3
    assert result.already_active_count == 1
    assert result.granted_count == 2
    assert result.failed_count == 0
    # 整批只 commit 一次，不再每位使用者各自 commit。
    assert session.commit.await_count == 1
    admin_service.get_user_access_records.assert_not_awaited()
    assert epoch_service.prepublish_epoch.await_count == 2
    assert epoch_service.repair_epoch.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_target_ids_will_pass_them_through_unchanged() -> None:
    """`user_ids` 現為必填清單（不再支援省略代表全部使用者），Use Case 原樣轉交給 Service 過濾存在的 id。"""
    session = AsyncMock(spec=AsyncSession)
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[5])
    admin_service._grant_module_access_uncommitted = AsyncMock(return_value=(_fake_module_access_row(user_id=5), 1))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(return_value=None)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.grant_module_access_bulk(
        ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[5])
    )

    admin_service.get_target_user_ids_for_bulk_grant.assert_awaited_once_with([5])
    assert result.total_user_count == 1
    assert result.granted_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_one_user_fails_will_continue_others() -> None:
    """user 1 處理失敗（例如過程中被刪除），不應中止整批，user 2 仍要照常處理。"""
    session = AsyncMock(spec=AsyncSession)
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[1, 2])

    async def _grant_uncommitted(user_id: int, obj_in: ModuleAccessInput) -> tuple[SimpleNamespace, int]:
        if user_id == 1:
            raise NotFoundError(message="使用者不存在")
        return _fake_module_access_row(user_id=user_id), 99

    admin_service._grant_module_access_uncommitted = AsyncMock(side_effect=_grant_uncommitted)
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(return_value=None)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.grant_module_access_bulk(
        ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[1, 2])
    )

    assert result.total_user_count == 2
    assert result.failed_count == 1
    assert result.granted_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_unexpected_error_will_propagate_not_swallow() -> None:
    """非 AppExceptionError（未預期的程式錯誤）必須往外拋出，不可被計入 failed_count。"""
    session = AsyncMock(spec=AsyncSession)
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[1])
    admin_service._grant_module_access_uncommitted = AsyncMock(side_effect=RuntimeError("未預期的程式錯誤"))
    use_case = _use_case(session=session, admin_service=admin_service)

    with pytest.raises(RuntimeError, match="未預期的程式錯誤"):
        await use_case.grant_module_access_bulk(
            ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[1])
        )

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_requested_ids_match_no_user_will_count_all_as_failed() -> None:
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[])
    use_case = _use_case(admin_service=admin_service)

    result = await use_case.grant_module_access_bulk(
        ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[999, 998, 999])
    )

    # 重複 id 先去重：請求 2 個不同 id，皆無對應使用者 → 全部算失敗
    assert result.total_user_count == 2
    assert result.granted_count == 0
    assert result.already_active_count == 0
    assert result.failed_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_empty_request_will_return_zero_counts() -> None:
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[])
    use_case = _use_case(admin_service=admin_service)

    # schema 要求 min_length=1；以 model_construct 繞過，驗證 Use Case 本身對空請求不誤報失敗
    result = await use_case.grant_module_access_bulk(
        ModuleAccessBulkGrantInput.model_construct(module_code=ModuleCode.DIET_LOG, user_ids=[])
    )

    assert result.total_user_count == 0
    assert result.granted_count == 0
    assert result.already_active_count == 0
    assert result.failed_count == 0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_one_repair_epoch_failure_will_still_return_result() -> None:
    """commit 已成功後，單一使用者 repair_epoch 失敗只記錄警告，不讓整批操作對外回傳失敗。"""
    session = AsyncMock(spec=AsyncSession)
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[1, 2])
    admin_service._grant_module_access_uncommitted = AsyncMock(
        side_effect=lambda user_id, obj_in: (_fake_module_access_row(user_id=user_id), user_id + 10)  # noqa: ARG005
    )
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(side_effect=[EpochSyncError(), None])
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.grant_module_access_bulk(
        ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[1, 2])
    )

    assert result.granted_count == 2
    session.commit.assert_awaited_once()
    assert epoch_service.repair_epoch.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_second_prepublish_failure_will_propagate_without_commit() -> None:
    """第一位 prepublish 成功、第二位失敗時錯誤往外拋，整批不 commit、也不開始 repair（known-design §45）。"""
    session = AsyncMock(spec=AsyncSession)
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[1, 2])
    admin_service._grant_module_access_uncommitted = AsyncMock(
        side_effect=lambda user_id, obj_in: (_fake_module_access_row(user_id=user_id), user_id + 10)  # noqa: ARG005
    )
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(side_effect=[None, EpochSyncError()])
    epoch_service.repair_epoch = AsyncMock(return_value=None)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    with pytest.raises(EpochSyncError):
        await use_case.grant_module_access_bulk(
            ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[1, 2])
        )

    assert epoch_service.prepublish_epoch.await_count == 2
    session.commit.assert_not_awaited()
    epoch_service.repair_epoch.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_bulk_given_duplicate_and_missing_ids_will_dedupe_and_count_missing_as_failed() -> (
    None
):
    """請求 [1, 1, 2, 999]：去重後 3 筆，999 不存在須計入 failed_count，total 為去重後的請求數。"""
    session = AsyncMock(spec=AsyncSession)
    admin_service = AsyncMock(spec=AdminService)
    admin_service.get_target_user_ids_for_bulk_grant = AsyncMock(return_value=[1, 2])
    admin_service._grant_module_access_uncommitted = AsyncMock(
        side_effect=lambda user_id, _obj_in: (_fake_module_access_row(user_id=user_id), user_id + 10)
    )
    epoch_service = AsyncMock(spec=PermissionEpochService)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.grant_module_access_bulk(
        ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[1, 1, 2, 999])
    )

    admin_service.get_target_user_ids_for_bulk_grant.assert_awaited_once_with([1, 2, 999])
    assert result.total_user_count == 3
    assert result.granted_count == 2
    assert result.already_active_count == 0
    assert result.failed_count == 1
    assert session.commit.await_count == 1
