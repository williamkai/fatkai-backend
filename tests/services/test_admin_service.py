# tests/services/test_admin_service.py
"""AdminService 單元測試（涵蓋主要成功與錯誤分支）。"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.admin_schema import (
    ModuleAccessInput,
    ModuleAccessSearchParams,
    SystemModuleUpdate,
    UserRoleCreate,
    UserRoleUpdate,
    UserSearchParams,
    UserUpdateAdmin,
)
from app.features.user.services.admin_service import AdminService
from app.shared.base_schema import PageData
from app.shared.constants import ModuleAccessStatus, ModuleCode, RoleName
from tests.support.sqlalchemy_stubs import stub_begin_nested

# 固定時間，避免測試依賴「現在」
_FIXED_DT = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


def _fake_user_read_admin(**overrides: object) -> SimpleNamespace:
    """可供 UserReadAdmin.model_validate 使用的假使用者。"""
    base: dict[str, object] = {
        "id": 1,
        "user_uuid": "550e8400-e29b-41d4-a716-446655440000",
        "username": "admin_user",
        "email": "admin_user@example.com",
        "is_active": True,
        "created_at": _FIXED_DT,
        "role_id": 2,
        "role_name": "user",
        "permission_epoch": 0,
        "profile": None,
        "module_access": [],
    }
    merged: dict[str, object] = {**base, **overrides}
    return SimpleNamespace(**merged)


def _fake_system_module(**overrides: object) -> SimpleNamespace:
    """SystemModuleRead 用假模組。"""
    base: dict[str, object] = {
        "id": 10,
        "code": ModuleCode.DIET_LOG.value,
        "name": "飲食紀錄",
        "description": "說明",
        "is_active": True,
    }
    merged: dict[str, object] = {**base, **overrides}
    return SimpleNamespace(**merged)


def _fake_module_access_row(**overrides: object) -> SimpleNamespace:
    """UserModuleAccessRead 用假授權紀錄。"""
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
    merged: dict[str, object] = {**base, **overrides}
    return SimpleNamespace(**merged)


def _fake_user_role(**overrides: object) -> SimpleNamespace:
    """UserRoleRead 用假角色。"""
    base: dict[str, object] = {
        "id": 3,
        "name": "editor",
        "display_name": "編輯",
        "permissions": ["read"],
        "is_default": False,
    }
    merged: dict[str, object] = {**base, **overrides}
    return SimpleNamespace(**merged)


def _admin_service(
    mock_db: AsyncMock,
    *,
    system_module_repo: SystemModuleRepository | None = None,
    user_module_access_repo: UserModuleAccessRepository | None = None,
    user_repo: UserRepository | None = None,
    role_repo: UserRoleRepository | None = None,
) -> AdminService:
    """組裝 AdminService，未傳入的 repository 以 AsyncMock(spec=...) 補齊。"""
    return AdminService(
        mock_db,
        system_module_repo if system_module_repo is not None else AsyncMock(spec=SystemModuleRepository),
        user_module_access_repo if user_module_access_repo is not None else AsyncMock(spec=UserModuleAccessRepository),
        user_repo if user_repo is not None else AsyncMock(spec=UserRepository),
        role_repo if role_repo is not None else AsyncMock(spec=UserRoleRepository),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_users_given_repo_returns_page_will_map_to_user_read_admin(mock_db: AsyncMock) -> None:
    """get_users：Repository 回傳分頁資料時，應轉成 UserReadAdmin 並把查詢參數原樣傳給 get_all_users。"""
    user_row = _fake_user_read_admin()
    page = PageData(
        items=[user_row],
        total=1,
        page=1,
        per_page=20,
        total_pages=1,
    )
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_all_users = AsyncMock(return_value=page)

    svc = _admin_service(mock_db, user_repo=user_repo)
    params = UserSearchParams(page=1, per_page=20, keyword=None, is_active=None, role_id=None)
    result = await svc.get_users(params)

    assert result.total == 1
    assert len(result.items) == 1
    assert result.items[0].email == "admin_user@example.com"
    user_repo.get_all_users.assert_awaited_once_with(
        page=1,
        per_page=20,
        keyword=None,
        is_active=None,
        role_id=None,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_existing_user_will_return(mock_db: AsyncMock) -> None:
    """update_user_status_uncommitted：更新成功時應回傳驗證後的管理端使用者資料。
    is_active 由 False 改為 True 是真正的值變動（非 no-op），才會 bump epoch。"""
    target = SimpleNamespace(
        id=1,
        is_active=False,
        is_admin=False,
        role_name=RoleName.USER,
    )
    updated = _fake_user_read_admin(email="new@example.com")
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)
    user_repo.update = AsyncMock(return_value=updated)
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=SimpleNamespace(id=3, name=RoleName.USER))

    svc = _admin_service(mock_db, user_repo=user_repo, role_repo=role_repo)
    out, new_epoch = await svc._update_user_status_uncommitted(1, UserUpdateAdmin(is_active=True, role_id=3))

    mock_db.commit.assert_not_awaited()
    assert out.email == "new@example.com"
    assert new_epoch is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_missing_user_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_user_status_uncommitted：目標不存在時應拋 NotFoundError。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(side_effect=NotFoundError(message="使用者不存在"))

    svc = _admin_service(mock_db, user_repo=user_repo)

    with pytest.raises(NotFoundError, match="使用者不存在"):
        await svc._update_user_status_uncommitted(1, UserUpdateAdmin.model_validate({"is_active": False}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_admin_deactivate_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """唯一 admin 不可停權。"""
    target = SimpleNamespace(id=1, is_active=True, is_admin=True, role_name=RoleName.ADMIN)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)

    svc = _admin_service(mock_db, user_repo=user_repo)
    with pytest.raises(BusinessError, match="唯一的管理員"):
        await svc._update_user_status_uncommitted(1, UserUpdateAdmin.model_validate({"is_active": False}))
    user_repo.update.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_admin_demote_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """唯一 admin 不可降為 user。"""
    target = SimpleNamespace(id=1, is_active=True, is_admin=True, role_name=RoleName.ADMIN)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=SimpleNamespace(id=2, name=RoleName.USER.value))

    svc = _admin_service(mock_db, user_repo=user_repo, role_repo=role_repo)
    with pytest.raises(BusinessError, match="唯一的管理員"):
        await svc._update_user_status_uncommitted(1, UserUpdateAdmin.model_validate({"role_id": 2}))
    user_repo.update.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_regular_user_promote_to_admin_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """一般 User 不可被指派為唯一 admin。"""
    target = SimpleNamespace(id=1, is_active=True, is_admin=False, role_name=RoleName.USER)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=SimpleNamespace(id=1, name=RoleName.ADMIN.value))

    svc = _admin_service(mock_db, user_repo=user_repo, role_repo=role_repo)
    with pytest.raises(BusinessError, match="唯一最高權限者"):
        await svc._update_user_status_uncommitted(
            1,
            UserUpdateAdmin.model_validate({"role_id": 1}),
        )
    user_repo.update.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_all_modules_given_repo_returns_list_will_validate_each(mock_db: AsyncMock) -> None:
    """get_all_modules：應列出全部系統模組並逐筆轉成 SystemModuleRead。"""
    mod = _fake_system_module(id=1)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_all = AsyncMock(return_value=[mod])

    svc = _admin_service(mock_db, system_module_repo=system_module_repo)
    rows = await svc.get_all_modules()

    assert len(rows) == 1
    assert rows[0].id == 1
    assert rows[0].code == ModuleCode.DIET_LOG.value


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_module_uncommitted_given_missing_module_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_module_uncommitted：get_by_id 找不到模組時應拋 NotFoundError。"""
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_id = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, system_module_repo=system_module_repo)
    with pytest.raises(NotFoundError, match="找不到該模組"):
        await svc._update_module_uncommitted(
            99,
            SystemModuleUpdate(name="x", description=None),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_module_uncommitted_given_existing_will_update_without_commit(mock_db: AsyncMock) -> None:
    """update_module_uncommitted：模組存在時呼叫 update 並回傳 SystemModuleRead，commit 交給 Use Case。"""
    existing = _fake_system_module()
    updated = _fake_system_module(name="新名稱")
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_id = AsyncMock(return_value=existing)
    system_module_repo.update = AsyncMock(return_value=updated)

    svc = _admin_service(mock_db, system_module_repo=system_module_repo)
    out = await svc._update_module_uncommitted(10, SystemModuleUpdate(name="新名稱", description=None))

    mock_db.commit.assert_not_awaited()
    assert out.name == "新名稱"


@pytest.mark.unit
def test_system_module_update_given_explicit_null_name_will_raise_validation_error() -> None:
    """SystemModuleUpdate：explicit null name 應於 schema 層 422，而非讓 DB NOT NULL 約束炸 500。"""
    with pytest.raises(ValidationError):
        SystemModuleUpdate.model_validate({"name": None})


@pytest.mark.unit
def test_system_module_update_given_explicit_null_is_active_will_raise_validation_error() -> None:
    """SystemModuleUpdate：explicit null is_active 應於 schema 層 422，而非讓 DB NOT NULL 約束炸 500。"""
    with pytest.raises(ValidationError):
        SystemModuleUpdate.model_validate({"is_active": None})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_target_user_ids_for_bulk_grant_given_ids_will_filter_via_repo(mock_db: AsyncMock) -> None:
    """帶入 id 清單：轉交給 repo 過濾出實際存在的 id（不存在的靜默略過）。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_existing_user_ids = AsyncMock(return_value=[1])
    svc = _admin_service(mock_db, user_repo=user_repo)

    result = await svc.get_target_user_ids_for_bulk_grant([1, 999])

    assert result == [1]
    user_repo.get_existing_user_ids.assert_awaited_once_with([1, 999])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_user_access_records_given_unknown_user_will_raise_not_found(mock_db: AsyncMock) -> None:
    """get_user_access_records：使用者不存在時應拋 NotFoundError，不查授權列表。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, user_repo=user_repo)
    with pytest.raises(NotFoundError, match="使用者不存在"):
        await svc.get_user_access_records(1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_user_access_records_given_user_will_return_validated_list(mock_db: AsyncMock) -> None:
    """get_user_access_records：使用者存在時應回傳該使用者的模組授權列表（UserModuleAccessRead）。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=object())
    row = _fake_module_access_row()
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_records_by_user_id = AsyncMock(return_value=[row])

    svc = _admin_service(mock_db, user_repo=user_repo, user_module_access_repo=umar)
    out = await svc.get_user_access_records(1)

    assert len(out) == 1
    assert out[0].module_code == ModuleCode.DIET_LOG.value


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_uncommitted_given_no_module_will_raise_not_found(mock_db: AsyncMock) -> None:
    """grant_module_access_uncommitted：系統模組代碼不存在時應拋 NotFoundError（模組不存在）。"""
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, system_module_repo=system_module_repo)
    with pytest.raises(NotFoundError, match="模組不存在"):
        await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_uncommitted_given_no_user_will_raise_not_found(mock_db: AsyncMock) -> None:
    """grant_module_access_uncommitted：使用者不存在時應拋 NotFoundError。"""
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=_fake_system_module())
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, system_module_repo=system_module_repo, user_repo=user_repo)
    with pytest.raises(NotFoundError, match="使用者不存在"):
        await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_uncommitted_given_existing_active_will_return_without_create(
    mock_db: AsyncMock,
) -> None:
    """grant_module_access_uncommitted：授權已是 ACTIVE 時應回傳現有狀態且不建立新紀錄；
    no-op 不 bump epoch，呼叫端據此略過 prepublish/repair 的 Redis 往返。"""
    module = _fake_system_module()
    existing = _fake_module_access_row(status=ModuleAccessStatus.ACTIVE)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(return_value=existing)

    svc = _admin_service(
        mock_db,
        system_module_repo=system_module_repo,
        user_repo=user_repo,
        user_module_access_repo=umar,
    )
    out, new_epoch = await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    umar.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    assert out.status == ModuleAccessStatus.ACTIVE
    assert new_epoch is None


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status", [ModuleAccessStatus.PENDING, ModuleAccessStatus.REJECTED, ModuleAccessStatus.REVOKED]
)
async def test_grant_module_access_uncommitted_given_inactive_status_will_activate(
    mock_db: AsyncMock, status: ModuleAccessStatus
) -> None:
    """非 ACTIVE 紀錄應條件式轉為 ACTIVE、bump epoch 並回傳最新紀錄。"""
    module = _fake_system_module()
    pending = _fake_module_access_row(status=status)
    final_row = _fake_module_access_row(status=ModuleAccessStatus.ACTIVE)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[pending, final_row])
    umar.set_status_if_changed = AsyncMock(return_value=True)

    svc = _admin_service(
        mock_db,
        system_module_repo=system_module_repo,
        user_repo=user_repo,
        user_module_access_repo=umar,
    )
    out, new_epoch = await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    umar.set_status_if_changed.assert_awaited_once_with(1, module.id, ModuleAccessStatus.ACTIVE, clear_admin_note=True)
    mock_db.commit.assert_not_awaited()
    assert out.status == ModuleAccessStatus.ACTIVE
    assert new_epoch == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_uncommitted_given_stale_pending_already_activated_will_not_bump_epoch(
    mock_db: AsyncMock,
) -> None:
    """兩個 Admin 同時 grant 同一 PENDING row：後到者條件式 UPDATE 改不到 row，不重複 bump epoch。"""
    module = _fake_system_module()
    stale_pending = _fake_module_access_row(status=ModuleAccessStatus.PENDING)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[stale_pending, _fake_module_access_row(status=ModuleAccessStatus.ACTIVE)])
    umar.set_status_if_changed = AsyncMock(return_value=False)

    svc = _admin_service(
        mock_db, system_module_repo=system_module_repo, user_repo=user_repo, user_module_access_repo=umar
    )
    out, new_epoch = await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    user_repo.increment_permission_epoch.assert_not_awaited()
    assert new_epoch is None
    assert out.status == ModuleAccessStatus.ACTIVE


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_uncommitted_given_no_record_will_create(mock_db: AsyncMock) -> None:
    """grant_module_access_uncommitted：尚無授權紀錄時應 create ACTIVE 並回傳 get_record 的最終結果。"""
    module = _fake_system_module()
    final_row = _fake_module_access_row()
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[None, final_row])
    umar.create = AsyncMock(return_value=None)

    svc = _admin_service(
        mock_db,
        system_module_repo=system_module_repo,
        user_repo=user_repo,
        user_module_access_repo=umar,
    )
    out, _new_epoch = await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    umar.create.assert_awaited_once()
    mock_db.commit.assert_not_awaited()
    assert out.module_id == 10


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_uncommitted_given_concurrent_first_insert_race_will_activate_winner(
    mock_db: AsyncMock,
) -> None:
    """首次無 row 時並行 INSERT（User apply 先勝出為 PENDING），
    Admin grant 應僅回滾該筆 SAVEPOINT（不影響共用 session 中其他已 flush 的資料）後
    把 winner row 升為 ACTIVE，維持 Admin ACTIVE 優先，而非未翻譯 500。"""
    stub_begin_nested(mock_db)
    module = _fake_system_module()
    final_row = _fake_module_access_row(status=ModuleAccessStatus.ACTIVE)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[None, final_row])
    umar.create = AsyncMock(side_effect=_raise_db_unique_violation)
    umar.set_status_if_changed = AsyncMock(return_value=True)

    svc = _admin_service(
        mock_db,
        system_module_repo=system_module_repo,
        user_repo=user_repo,
        user_module_access_repo=umar,
    )
    out, _new_epoch = await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    mock_db.begin_nested.assert_called_once()
    mock_db.rollback.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    umar.set_status_if_changed.assert_awaited_once_with(1, module.id, ModuleAccessStatus.ACTIVE, clear_admin_note=True)
    user_repo.increment_permission_epoch.assert_awaited_once_with(1)
    assert out.module_id == 10


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_uncommitted_given_concurrent_admin_winner_will_skip_redundant_update(
    mock_db: AsyncMock,
) -> None:
    """另一個 Admin grant 先 INSERT 為 ACTIVE：loser 條件式 UPDATE 改不到 row，維持冪等且不 bump epoch。"""
    stub_begin_nested(mock_db)
    module = _fake_system_module()
    active_winner = _fake_module_access_row(status=ModuleAccessStatus.ACTIVE)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[None, active_winner])
    umar.create = AsyncMock(side_effect=_raise_db_unique_violation)
    umar.set_status_if_changed = AsyncMock(return_value=False)

    svc = _admin_service(
        mock_db,
        system_module_repo=system_module_repo,
        user_repo=user_repo,
        user_module_access_repo=umar,
    )
    out, new_epoch = await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    mock_db.begin_nested.assert_called_once()
    mock_db.rollback.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    user_repo.increment_permission_epoch.assert_not_awaited()
    assert new_epoch is None
    assert out.module_id == 10


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_given_no_module_will_raise_not_found(mock_db: AsyncMock) -> None:
    """revoke_module_access_uncommitted：模組不存在時應拋 NotFoundError。"""
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, system_module_repo=system_module_repo)
    with pytest.raises(NotFoundError, match="模組不存在"):
        await svc._revoke_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_uncommitted_given_no_existing_or_revoked_will_raise_not_found(
    mock_db: AsyncMock,
) -> None:
    """revoke_module_access_uncommitted：無授權紀錄時應拋 NotFoundError（原本就沒有此模組權限）。"""
    module = _fake_system_module()
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(return_value=None)

    svc = _admin_service(
        mock_db, system_module_repo=system_module_repo, user_repo=user_repo, user_module_access_repo=umar
    )
    with pytest.raises(NotFoundError, match="原本就沒有此模組權限"):
        await svc._revoke_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_uncommitted_given_active_will_revoke(
    mock_db: AsyncMock,
) -> None:
    """revoke_module_access_uncommitted：授權為 ACTIVE 時應更新為 REVOKED 並回傳最終紀錄。"""
    module = _fake_system_module()
    user = _fake_user_read_admin()
    existing = _fake_module_access_row(status=ModuleAccessStatus.ACTIVE)
    final_row = _fake_module_access_row(
        status=ModuleAccessStatus.REVOKED,
        admin_note="管理員手動撤銷",
    )
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=user)
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.set_status_if_changed = AsyncMock(return_value=True)
    umar.get_record = AsyncMock(side_effect=[existing, final_row])

    svc = _admin_service(
        mock_db,
        system_module_repo=system_module_repo,
        user_repo=user_repo,
        user_module_access_repo=umar,
    )
    out, _new_epoch = await svc._revoke_module_access_uncommitted(
        1,
        ModuleAccessInput(module_code=ModuleCode.DIET_LOG),
    )
    mock_db.commit.assert_not_awaited()
    assert out.status == ModuleAccessStatus.REVOKED


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("status", [ModuleAccessStatus.REJECTED, ModuleAccessStatus.REVOKED])
async def test_revoke_module_access_uncommitted_given_terminal_status_will_return_without_bump(
    mock_db: AsyncMock,
    status: ModuleAccessStatus,
) -> None:
    """已拒絕或撤銷時保持狀態與備註，不 bump epoch。"""
    module = _fake_system_module()
    existing = _fake_module_access_row(status=status)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(return_value=existing)

    svc = _admin_service(
        mock_db, system_module_repo=system_module_repo, user_repo=user_repo, user_module_access_repo=umar
    )
    out, new_epoch = await svc._revoke_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    umar.update.assert_not_awaited()
    umar.set_status_if_changed.assert_not_awaited()
    user_repo.increment_permission_epoch.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    assert out is existing
    assert out.status == status
    assert new_epoch is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_uncommitted_given_pending_will_reject_without_bump(
    mock_db: AsyncMock,
) -> None:
    """拒絕申請不改變 active_modules，現有 token 無須失效。"""
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code.return_value = _fake_system_module()
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id.return_value = _fake_user_read_admin()
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record.side_effect = [
        _fake_module_access_row(status=ModuleAccessStatus.PENDING),
        _fake_module_access_row(status=ModuleAccessStatus.REJECTED, admin_note="管理員拒絕申請"),
    ]
    umar.set_status_if_changed.return_value = True
    svc = _admin_service(
        mock_db, system_module_repo=system_module_repo, user_repo=user_repo, user_module_access_repo=umar
    )

    out, new_epoch = await svc._revoke_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    assert umar.get_record.await_args_list[0].kwargs == {"for_update": True}
    umar.set_status_if_changed.assert_awaited_once_with(1, 10, ModuleAccessStatus.REJECTED, admin_note="管理員拒絕申請")
    user_repo.increment_permission_epoch.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    assert out.status == ModuleAccessStatus.REJECTED
    assert out.admin_note == "管理員拒絕申請"
    assert new_epoch is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_access_records_given_repo_page_will_return_page_data(mock_db: AsyncMock) -> None:
    """search_access_records：應轉呼叫 Repository 分頁搜尋並包成 PageData[UserModuleAccessRead]。"""
    row = _fake_module_access_row()
    page = PageData(items=[row], total=1, page=1, per_page=20, total_pages=1)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.search_access_records = AsyncMock(return_value=page)

    svc = _admin_service(mock_db, user_module_access_repo=umar)
    params = ModuleAccessSearchParams(
        keyword=None,
        module_code=None,
        status=None,
        page=1,
        per_page=20,
    )
    result = await svc.search_access_records(params)

    assert result.total == 1
    assert result.items[0].user_id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_all_roles_given_roles_exist_will_map_roles(mock_db: AsyncMock) -> None:
    """get_all_roles：應回傳全部角色並逐筆轉成 UserRoleRead。"""
    role = _fake_user_role()
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_all = AsyncMock(return_value=[role])

    svc = _admin_service(mock_db, role_repo=role_repo)
    rows = await svc.get_all_roles()

    assert len(rows) == 1
    assert rows[0].name == "editor"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_role_given_duplicate_name_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_role：角色名稱已存在時應拋 ConflictError。"""
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_name = AsyncMock(return_value=object())

    svc = _admin_service(mock_db, role_repo=role_repo)
    body = UserRoleCreate(name=RoleName.USER, display_name="編輯", permissions=[], is_default=False)
    with pytest.raises(ConflictError, match="已存在"):
        await svc.create_role(body)


@pytest.mark.unit
def test_user_role_create_given_custom_name_will_raise_validation_error() -> None:
    """UserRoleCreate：自訂角色代碼應於 schema 層 422。"""
    with pytest.raises(ValidationError):
        UserRoleCreate(name="editor", display_name="編輯", permissions=[], is_default=False)  # type: ignore[arg-type]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_role_given_new_name_will_create_commit(mock_db: AsyncMock) -> None:
    """create_role：合法 RoleName 且名稱可用時應建立角色、commit 並回傳 UserRoleRead。"""
    created = _fake_user_role(name=RoleName.USER, display_name="一般會員")
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_name = AsyncMock(return_value=None)
    role_repo.create = AsyncMock(return_value=created)

    svc = _admin_service(mock_db, role_repo=role_repo)
    body = UserRoleCreate(name=RoleName.USER, display_name="一般會員", permissions=[], is_default=False)
    out = await svc.create_role(body)

    mock_db.commit.assert_awaited_once()
    assert out.name == RoleName.USER


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_role_given_missing_role_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_role：角色不存在時應拋 NotFoundError。"""
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, role_repo=role_repo)
    with pytest.raises(NotFoundError, match="角色不存在"):
        await svc.update_role(1, UserRoleUpdate.model_validate({}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_role_given_admin_role_and_permissions_without_all_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """update_role：admin 角色若被更新 permissions 且不含 all，應拋 BusinessError（不可移除超管權限）。"""
    admin_role = SimpleNamespace(id=1, name=RoleName.ADMIN, permissions=["all"])
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=admin_role)

    svc = _admin_service(mock_db, role_repo=role_repo)

    with pytest.raises(BusinessError, match="超級管理員"):
        await svc.update_role(
            1,
            UserRoleUpdate.model_validate({"permissions": ["read"]}),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_role_given_non_admin_will_update_commit(mock_db: AsyncMock) -> None:
    """update_role：非 admin 角色更新成功時應 commit 並回傳更新後的 UserRoleRead。"""
    role = _fake_user_role(id=5)
    updated = _fake_user_role(id=5, display_name="新顯示")
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=role)
    role_repo.update = AsyncMock(return_value=updated)

    svc = _admin_service(mock_db, role_repo=role_repo)
    out = await svc.update_role(
        5,
        UserRoleUpdate.model_validate({"display_name": "新顯示"}),
    )

    mock_db.commit.assert_awaited_once()
    assert out.display_name == "新顯示"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_role_given_role_deleted_concurrently_will_raise_not_found_without_commit(
    mock_db: AsyncMock,
) -> None:
    """update_role：preflight 後角色被併發刪除（update 回 None）時應拋 NotFoundError 且不 commit。"""
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=_fake_user_role(id=5))
    role_repo.update = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, role_repo=role_repo)
    with pytest.raises(NotFoundError, match="角色不存在"):
        await svc.update_role(5, UserRoleUpdate.model_validate({"display_name": "新顯示"}))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_role_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_role：角色不存在時應拋 NotFoundError。"""
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, role_repo=role_repo)
    with pytest.raises(NotFoundError, match="角色不存在"):
        await svc.delete_role(99)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_role_given_admin_role_will_raise_business_error(mock_db: AsyncMock) -> None:
    """delete_role：系統 admin 角色不可刪除，應拋 BusinessError。"""
    admin_role = SimpleNamespace(id=1, name=RoleName.ADMIN, is_default=False)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=admin_role)

    svc = _admin_service(mock_db, role_repo=role_repo)

    with pytest.raises(BusinessError, match="無法刪除系統內建角色"):
        await svc.delete_role(1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_role_given_default_member_role_will_raise_business_error(mock_db: AsyncMock) -> None:
    """delete_role：系統 user 角色不可刪除，應拋 BusinessError。"""
    member = SimpleNamespace(id=2, name=RoleName.USER, is_default=True)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=member)

    svc = _admin_service(mock_db, role_repo=role_repo)

    with pytest.raises(BusinessError, match="無法刪除系統內建角色"):
        await svc.delete_role(2)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_role_given_deletable_will_delete_commit(mock_db: AsyncMock) -> None:
    """delete_role：一般可刪除角色應呼叫 delete、commit 並回傳 True。"""
    role = _fake_user_role(name="temp", is_default=False)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=role)
    role_repo.delete = AsyncMock(return_value=None)

    svc = _admin_service(mock_db, role_repo=role_repo)
    ok = await svc.delete_role(3)

    assert ok is True
    mock_db.commit.assert_awaited_once()
    role_repo.delete.assert_awaited_once_with(3)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_role_given_bound_users_will_raise_conflict_error(mock_db: AsyncMock) -> None:
    """delete_role：仍有 User 綁定的歷史自訂角色應把 FK IntegrityError 翻譯成 ConflictError，而非未翻譯 500。"""
    role = _fake_user_role(name="legacy_editor", is_default=False)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=role)
    role_repo.delete = AsyncMock(side_effect=_raise_db_unique_violation)

    svc = _admin_service(mock_db, role_repo=role_repo)
    with pytest.raises(ConflictError, match="此角色仍有使用者綁定，請先移轉使用者後再刪除"):
        await svc.delete_role(3)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_custom_role_id_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """update_user_status_uncommitted：指派非 admin/user 角色時應拋 BusinessError。"""
    editor_role = SimpleNamespace(id=9, name="editor")
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=editor_role)
    user_repo = AsyncMock(spec=UserRepository)

    svc = _admin_service(mock_db, user_repo=user_repo, role_repo=role_repo)
    with pytest.raises(BusinessError, match="v1 僅支援 admin／user 角色"):
        await svc._update_user_status_uncommitted(1, UserUpdateAdmin.model_validate({"role_id": 9}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_user_role_id_will_succeed(mock_db: AsyncMock) -> None:
    """update_user_status_uncommitted：指派 user 角色時應成功；target 本來就是 user 角色，
    這是 no-op 重新指派，不應 bump epoch。"""
    user_role = SimpleNamespace(id=2, name=RoleName.USER)
    target = SimpleNamespace(id=1, is_active=True, is_admin=False, role_name=RoleName.USER)
    user = _fake_user_read_admin(role_id=2)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=user_role)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)
    user_repo.update = AsyncMock(return_value=user)
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)
    svc = _admin_service(mock_db, user_repo=user_repo, role_repo=role_repo)
    out, new_epoch = await svc._update_user_status_uncommitted(1, UserUpdateAdmin.model_validate({"role_id": 2}))

    assert out.role_id == 2
    assert new_epoch is None
    user_repo.update.assert_awaited_once()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
def test_user_update_admin_given_explicit_null_is_active_will_raise_validation_error() -> None:
    """UserUpdateAdmin：explicit null is_active 應於 schema 層 422。"""
    with pytest.raises(ValidationError):
        UserUpdateAdmin.model_validate({"is_active": None})


@pytest.mark.unit
def test_user_update_admin_given_explicit_null_role_id_will_raise_validation_error() -> None:
    """UserUpdateAdmin：explicit null role_id 應於 schema 層 422。"""
    with pytest.raises(ValidationError):
        UserUpdateAdmin.model_validate({"role_id": None})


@pytest.mark.unit
def test_user_role_update_given_explicit_null_display_name_will_raise_validation_error() -> None:
    """UserRoleUpdate：explicit null display_name 應單獨於 schema 層 422。"""
    with pytest.raises(ValidationError):
        UserRoleUpdate.model_validate({"display_name": None})


@pytest.mark.unit
@pytest.mark.parametrize("display_name", ["", "   "])
def test_user_role_update_given_blank_display_name_will_raise_validation_error(display_name: str) -> None:
    """UserRoleUpdate：空字串或全空白 display_name 經 strip 後為空，應於 schema 層 422。"""
    with pytest.raises(ValidationError):
        UserRoleUpdate.model_validate({"display_name": display_name})


@pytest.mark.unit
def test_user_role_update_given_explicit_null_permissions_will_raise_validation_error() -> None:
    """UserRoleUpdate：explicit null permissions 應單獨於 schema 層 422，而非讓 DB NOT NULL 約束炸 500。"""
    with pytest.raises(ValidationError):
        UserRoleUpdate.model_validate({"permissions": None})


@pytest.mark.unit
def test_user_role_update_given_explicit_null_is_default_will_raise_validation_error() -> None:
    """UserRoleUpdate：explicit null is_default 應單獨於 schema 層 422。"""
    with pytest.raises(ValidationError):
        UserRoleUpdate.model_validate({"is_default": None})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_role_given_admin_set_default_will_raise_business_error(mock_db: AsyncMock) -> None:
    """update_role：admin 不可設為註冊預設角色。"""
    admin_role = SimpleNamespace(id=1, name=RoleName.ADMIN, permissions=["all"])
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=admin_role)

    svc = _admin_service(mock_db, role_repo=role_repo)
    with pytest.raises(BusinessError, match="僅 user 角色可設為公開註冊預設角色"):
        await svc.update_role(1, UserRoleUpdate.model_validate({"is_default": True}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_role_given_legacy_custom_role_set_default_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """update_role：非 user 的歷史自訂角色一樣不可設為註冊預設角色。"""
    legacy_role = SimpleNamespace(id=3, name="editor_legacy", permissions=[])
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=legacy_role)

    svc = _admin_service(mock_db, role_repo=role_repo)
    with pytest.raises(BusinessError, match="僅 user 角色可設為公開註冊預設角色"):
        await svc.update_role(3, UserRoleUpdate.model_validate({"is_default": True}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_role_given_clear_current_default_will_raise_business_error(mock_db: AsyncMock) -> None:
    """update_role：不可把 is_default 顯式清為 false，避免全庫變成零筆 default。"""
    user_role = SimpleNamespace(id=2, name=RoleName.USER, permissions=[])
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=user_role)

    svc = _admin_service(mock_db, role_repo=role_repo)
    with pytest.raises(BusinessError, match="註冊預設角色不可清空"):
        await svc.update_role(2, UserRoleUpdate.model_validate({"is_default": False}))

    role_repo.update.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_role_given_user_set_default_will_clear_flags_and_commit(mock_db: AsyncMock) -> None:
    """update_role：user 設為 default 時應先清除其他 default 再 commit。"""
    user_role = SimpleNamespace(id=2, name=RoleName.USER, permissions=[])
    updated = _fake_user_role(name=RoleName.USER, is_default=True)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_id = AsyncMock(return_value=user_role)
    role_repo.clear_default_flags = AsyncMock(return_value=None)
    role_repo.update = AsyncMock(return_value=updated)

    svc = _admin_service(mock_db, role_repo=role_repo)
    out = await svc.update_role(2, UserRoleUpdate.model_validate({"is_default": True}))

    role_repo.clear_default_flags.assert_awaited_once()
    mock_db.commit.assert_awaited_once()
    assert out.is_default is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_role_given_is_default_true_will_clear_flags_before_create(mock_db: AsyncMock) -> None:
    """create_role：is_default=True 時應先 clear_default_flags。"""
    created = _fake_user_role(name=RoleName.USER, is_default=True)
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_by_name = AsyncMock(return_value=None)
    role_repo.clear_default_flags = AsyncMock(return_value=None)
    role_repo.create = AsyncMock(return_value=created)

    svc = _admin_service(mock_db, role_repo=role_repo)
    body = UserRoleCreate(name=RoleName.USER, display_name="一般會員", permissions=[], is_default=True)
    await svc.create_role(body)

    role_repo.clear_default_flags.assert_awaited_once()
    mock_db.commit.assert_awaited_once()


# =====================================================================
# permission epoch bump 觸發測試
# =====================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_is_active_change_will_bump_permission_epoch(
    mock_db: AsyncMock,
) -> None:
    """update_user_status_uncommitted：is_active 變更時應遞增 permission_epoch 並回傳 new_epoch。"""
    target = SimpleNamespace(id=1, is_active=True, is_admin=False, role_name=RoleName.USER)
    user = _fake_user_read_admin()
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)
    user_repo.update = AsyncMock(return_value=user)
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)

    svc = _admin_service(mock_db, user_repo=user_repo)
    _out, new_epoch = await svc._update_user_status_uncommitted(
        1,
        UserUpdateAdmin.model_validate({"is_active": False}),
    )

    user_repo.increment_permission_epoch.assert_awaited_once_with(1)
    mock_db.commit.assert_not_awaited()
    assert new_epoch == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_update_overwrites_target_will_still_bump_epoch(
    mock_db: AsyncMock,
) -> None:
    """模擬 ORM identity map：update() 會把同一個 target 覆寫成新值，
    仍應依更新前狀態判定 is_active 已變更並 bump epoch。"""
    target = SimpleNamespace(id=1, is_active=True, is_admin=False, role_name=RoleName.USER)
    user = _fake_user_read_admin()

    async def _update_overwriting_target(_user_id: int, data: dict[str, object]) -> object:
        target.is_active = data["is_active"]
        return user

    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)
    user_repo.update = AsyncMock(side_effect=_update_overwriting_target)
    user_repo.increment_permission_epoch = AsyncMock(return_value=2)

    svc = _admin_service(mock_db, user_repo=user_repo)
    _out, new_epoch = await svc._update_user_status_uncommitted(
        1,
        UserUpdateAdmin.model_validate({"is_active": False}),
    )

    user_repo.increment_permission_epoch.assert_awaited_once_with(1)
    assert new_epoch == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_is_active_same_value_will_not_bump_epoch(
    mock_db: AsyncMock,
) -> None:
    """update_user_status_uncommitted：is_active 出現在 PATCH body 但值與現況相同（no-op）時，
    不應遞增 permission_epoch，避免強迫使用者現有有效的 access token 被判定為 stale。"""
    target = SimpleNamespace(id=1, is_active=True, is_admin=False, role_name=RoleName.USER)
    user = _fake_user_read_admin()
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)
    user_repo.update = AsyncMock(return_value=user)
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)

    svc = _admin_service(mock_db, user_repo=user_repo)
    _out, new_epoch = await svc._update_user_status_uncommitted(
        1,
        UserUpdateAdmin.model_validate({"is_active": True}),
    )

    user_repo.increment_permission_epoch.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    assert new_epoch is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_uncommitted_given_no_sensitive_fields_will_not_bump_epoch(
    mock_db: AsyncMock,
) -> None:
    """update_user_status_uncommitted：僅更新非敏感欄位時不應觸發 permission epoch bump。"""
    target = SimpleNamespace(id=1, is_active=True, is_admin=False, role_name=RoleName.USER)
    user = _fake_user_read_admin()
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=target)
    user_repo.update = AsyncMock(return_value=user)
    user_repo.increment_permission_epoch = AsyncMock(return_value=1)

    svc = _admin_service(mock_db, user_repo=user_repo)
    _out, new_epoch = await svc._update_user_status_uncommitted(
        1,
        UserUpdateAdmin.model_validate({}),
    )

    user_repo.increment_permission_epoch.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    assert new_epoch is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_uncommitted_given_new_record_will_bump_permission_epoch(
    mock_db: AsyncMock,
) -> None:
    """grant_module_access_uncommitted：成功授權新模組時應遞增 permission_epoch 並回傳 new_epoch。"""
    user = _fake_user_read_admin()
    final_row = _fake_module_access_row()
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=_fake_system_module())
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=user)
    user_repo.increment_permission_epoch = AsyncMock(return_value=2)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[None, final_row])
    umar.create = AsyncMock(return_value=None)

    svc = _admin_service(
        mock_db,
        system_module_repo=system_module_repo,
        user_repo=user_repo,
        user_module_access_repo=umar,
    )
    _out, new_epoch = await svc._grant_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    user_repo.increment_permission_epoch.assert_awaited_once_with(1)
    mock_db.commit.assert_not_awaited()
    assert new_epoch == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_uncommitted_given_active_will_bump_permission_epoch(
    mock_db: AsyncMock,
) -> None:
    """revoke_module_access_uncommitted：成功撤銷模組時應遞增 permission_epoch 並回傳 new_epoch。"""
    user = _fake_user_read_admin()
    module = _fake_system_module()
    existing = _fake_module_access_row(status=ModuleAccessStatus.ACTIVE)
    final_row = _fake_module_access_row(status=ModuleAccessStatus.REVOKED)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=user)
    user_repo.increment_permission_epoch = AsyncMock(return_value=3)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[existing, final_row])
    umar.set_status_if_changed = AsyncMock(return_value=True)

    svc = _admin_service(
        mock_db,
        system_module_repo=system_module_repo,
        user_repo=user_repo,
        user_module_access_repo=umar,
    )
    _out, new_epoch = await svc._revoke_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    user_repo.increment_permission_epoch.assert_awaited_once_with(1)
    mock_db.commit.assert_not_awaited()
    assert new_epoch == 3


@pytest.mark.unit
@pytest.mark.parametrize("schema", [UserSearchParams, ModuleAccessSearchParams])
def test_admin_search_params_given_keyword_over_100_chars_will_raise_validation_error(
    schema: type[UserSearchParams] | type[ModuleAccessSearchParams],
) -> None:
    """Admin 搜尋 keyword 超過 email 欄位上限 100 字元時 422，避免不可能命中的全表比對。"""
    assert schema.model_validate({"keyword": "a" * 100}).keyword == "a" * 100
    with pytest.raises(ValidationError):
        schema.model_validate({"keyword": "a" * 101})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_uncommitted_given_concurrent_revoke_won_will_not_bump_epoch(
    mock_db: AsyncMock,
) -> None:
    """兩個 Admin 同時 revoke：後到者條件式 UPDATE 改不到 row，不重複 bump epoch。"""
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=_fake_system_module())
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_id = AsyncMock(return_value=_fake_user_read_admin())
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(
        side_effect=[
            _fake_module_access_row(status=ModuleAccessStatus.ACTIVE),
            _fake_module_access_row(status=ModuleAccessStatus.REVOKED),
        ]
    )
    umar.set_status_if_changed = AsyncMock(return_value=False)

    svc = _admin_service(
        mock_db, system_module_repo=system_module_repo, user_repo=user_repo, user_module_access_repo=umar
    )
    _out, new_epoch = await svc._revoke_module_access_uncommitted(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    user_repo.increment_permission_epoch.assert_not_awaited()
    assert new_epoch is None
