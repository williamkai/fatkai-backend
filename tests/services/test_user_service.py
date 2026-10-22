# tests/services/test_user_service.py
"""UserService 單元測試（Repository 以 mock、ORM 以 SimpleNamespace 模擬）。"""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import DatabaseError
from app.core.exceptions.types import NotFoundError
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.user_preferences_schema import UserPreferences
from app.features.user.schemas.user_schema import UserProfileUpdate
from app.features.user.services import UserService
from app.features.user.services.user_service import _merge_preferences
from app.shared.constants import ModuleAccessStatus, ModuleCode, RoleName
from app.utils.date_utils import today_tpe

_TEST_USER_UUID = UUID("00000000-0000-0000-0000-000000000001")


def _user_read_source() -> SimpleNamespace:
    """可供 UserRead.model_validate 使用的最小假 ORM 屬性集合。"""
    return SimpleNamespace(
        id=1,
        user_uuid=_TEST_USER_UUID,
        username="kai",
        email="kai@example.com",
        is_active=True,
        role_name=RoleName.USER,
        active_modules=[],
        profile=None,
    )


def _locked_profile(*, preferences: dict | None = None) -> SimpleNamespace:
    """lock_or_create_profile 回傳的假 Profile（只需 preferences 供合併）。"""
    return SimpleNamespace(user_id=1, preferences=preferences)


def _user_with_profile_source(*, preferences: dict | None = None) -> SimpleNamespace:
    profile = SimpleNamespace(
        nickname="凱",
        purpose=None,
        gender=None,
        birthday=None,
        avatar_url=None,
        carbs_ratio=50,
        protein_ratio=20,
        fat_ratio=30,
        goal_type="maintain",
        calorie_offset=0,
        target_weight_kg=None,
        preferences=preferences or {},
    )
    return SimpleNamespace(
        id=1,
        user_uuid=_TEST_USER_UUID,
        username="kai",
        email="kai@example.com",
        is_active=True,
        role_name=RoleName.USER,
        active_modules=[],
        profile=profile,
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
    user_repo.lock_or_create_profile = AsyncMock(return_value=_locked_profile())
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
    profile = _locked_profile()
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.lock_or_create_profile = AsyncMock(return_value=profile)
    user_repo.update_profile = AsyncMock(return_value=_user_read_source())
    svc = _svc(mock_db, user_repo=user_repo)

    body = UserProfileUpdate.model_validate({"target_weight_kg": "72.555"})
    await svc.update_me(1, body)

    user_repo.update_profile.assert_awaited_once_with(
        profile=profile,
        profile_data={"target_weight_kg": Decimal("72.56")},
    )
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
def test_user_profile_update_given_target_weight_below_min_will_raise_validation_error() -> None:
    """UserProfileUpdate：target_weight_kg 低於 20 時驗證失敗。"""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate({"target_weight_kg": 10})


@pytest.mark.unit
def test_user_profile_update_given_future_birthday_will_reject_but_today_is_valid() -> None:
    from pydantic import ValidationError

    today = today_tpe()

    with pytest.raises(ValidationError, match="生日不可晚於今日"):
        UserProfileUpdate.model_validate({"birthday": today + timedelta(days=1)})

    assert UserProfileUpdate.model_validate({"birthday": today}).birthday == today


@pytest.mark.unit
def test_merge_preferences_given_search_keywords_will_replace_list() -> None:
    """_merge_preferences：search_keywords 整包替換，保留其他模組 key。"""
    current = {"version": 1, "diet_log": {"search_keywords": ["雞胸肉"]}}
    patch = {"diet_log": {"search_keywords": ["全家", "麥當勞"]}}
    merged = _merge_preferences(current, patch)
    validated = UserPreferences.model_validate(merged)
    assert validated.diet_log is not None
    assert validated.diet_log.search_keywords == ["全家", "麥當勞"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_me_given_preferences_only_will_merge_and_commit(mock_db: AsyncMock) -> None:
    """update_me：僅 PATCH preferences 時不影響其他 profile 欄位。"""
    mock_db.commit = AsyncMock()
    profile = _locked_profile(preferences={})
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.lock_or_create_profile = AsyncMock(return_value=profile)
    user_repo.update_profile = AsyncMock(return_value=_user_with_profile_source())
    svc = _svc(mock_db, user_repo=user_repo)

    body = UserProfileUpdate.model_validate({"preferences": {"diet_log": {"search_keywords": ["全家", "雞胸肉"]}}})
    await svc.update_me(1, body)

    user_repo.lock_or_create_profile.assert_awaited_once_with(1)
    user_repo.update_profile.assert_awaited_once()
    call_kwargs = user_repo.update_profile.await_args.kwargs
    assert call_kwargs["profile"] is profile
    assert call_kwargs["profile_data"]["preferences"]["diet_log"]["search_keywords"] == ["全家", "雞胸肉"]
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_me_given_nickname_only_will_not_touch_preferences(mock_db: AsyncMock) -> None:
    """update_me：僅 PATCH nickname 時不寫入 preferences。"""
    mock_db.commit = AsyncMock()
    profile = _locked_profile(preferences={"version": 1})
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.lock_or_create_profile = AsyncMock(return_value=profile)
    user_repo.update_profile = AsyncMock(return_value=_user_read_source())
    svc = _svc(mock_db, user_repo=user_repo)

    body = UserProfileUpdate.model_validate({"nickname": "新暱稱"})
    await svc.update_me(1, body)

    user_repo.update_profile.assert_awaited_once_with(
        profile=profile,
        profile_data={"nickname": "新暱稱"},
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_me_given_empty_patch_will_not_lock_profile_or_commit(mock_db: AsyncMock) -> None:
    """update_me：空 PATCH 直接回傳 get_me，不鎖定 Profile、不 commit。"""
    mock_db.commit = AsyncMock()
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=_user_read_source())
    svc = _svc(mock_db, user_repo=user_repo)

    await svc.update_me(1, UserProfileUpdate.model_validate({}))

    user_repo.lock_or_create_profile.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_me_given_preferences_patch_will_merge_into_locked_profile(mock_db: AsyncMock) -> None:
    """update_me：preferences 以鎖定後讀到的最新值為基底合併，保留其他模組 key（M-005）。"""
    mock_db.commit = AsyncMock()
    profile = _locked_profile(preferences={"version": 1, "diet_log": {"search_keywords": ["雞胸肉"]}})
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.lock_or_create_profile = AsyncMock(return_value=profile)
    user_repo.update_profile = AsyncMock(return_value=_user_with_profile_source())
    svc = _svc(mock_db, user_repo=user_repo)

    body = UserProfileUpdate.model_validate({"preferences": {"note": {"tag_shortcuts": ["旅行"]}}})
    await svc.update_me(1, body)

    preferences = user_repo.update_profile.await_args.kwargs["profile_data"]["preferences"]
    assert preferences["diet_log"]["search_keywords"] == ["雞胸肉"]
    assert preferences["note"]["tag_shortcuts"] == ["旅行"]


@pytest.mark.unit
def test_user_profile_update_given_too_many_search_keywords_will_raise_validation_error() -> None:
    """UserProfileUpdate：搜尋捷徑超過上限時驗證失敗。"""
    from pydantic import ValidationError

    keywords = [f"k{i}" for i in range(13)]
    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate({"preferences": {"diet_log": {"search_keywords": keywords}}})


@pytest.mark.unit
def test_merge_preferences_given_tag_shortcuts_will_replace_list_and_keep_other_module() -> None:
    """_merge_preferences：note.tag_shortcuts 整包替換，保留 diet_log 等其他模組 key。"""
    current = {"version": 1, "diet_log": {"search_keywords": ["雞胸肉"]}, "note": {"tag_shortcuts": ["讀書"]}}
    patch = {"note": {"tag_shortcuts": ["旅行", "健身"]}}
    merged = _merge_preferences(current, patch)
    validated = UserPreferences.model_validate(merged)
    assert validated.diet_log is not None
    assert validated.diet_log.search_keywords == ["雞胸肉"]
    assert validated.note is not None
    assert validated.note.tag_shortcuts == ["旅行", "健身"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_me_given_note_preferences_only_will_merge_and_commit(mock_db: AsyncMock) -> None:
    """update_me：僅 PATCH note.tag_shortcuts 時不影響其他 profile 欄位。"""
    mock_db.commit = AsyncMock()
    profile = _locked_profile(preferences={})
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.lock_or_create_profile = AsyncMock(return_value=profile)
    user_repo.update_profile = AsyncMock(return_value=_user_with_profile_source())
    svc = _svc(mock_db, user_repo=user_repo)

    body = UserProfileUpdate.model_validate({"preferences": {"note": {"tag_shortcuts": ["旅行", "健身"]}}})
    await svc.update_me(1, body)

    user_repo.lock_or_create_profile.assert_awaited_once_with(1)
    user_repo.update_profile.assert_awaited_once()
    call_kwargs = user_repo.update_profile.await_args.kwargs
    assert call_kwargs["profile"] is profile
    assert call_kwargs["profile_data"]["preferences"]["note"]["tag_shortcuts"] == ["旅行", "健身"]
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
def test_user_profile_update_given_too_many_tag_shortcuts_will_raise_validation_error() -> None:
    """UserProfileUpdate：標籤快篩超過上限時驗證失敗。"""
    from pydantic import ValidationError

    tags = [f"t{i}" for i in range(13)]
    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate({"preferences": {"note": {"tag_shortcuts": tags}}})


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


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_concurrent_first_insert_race_will_return_admin_winner_active(
    mock_db: AsyncMock,
) -> None:
    """M-SP2-B02-01：首次無 row 時並行 INSERT，Admin grant 先勝出時應回其 ACTIVE 結果而非未翻譯 500。"""
    module = SimpleNamespace(id=10, is_active=True, code=ModuleCode.DIET_LOG)
    winner = SimpleNamespace(id=99, status=ModuleAccessStatus.ACTIVE)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[None, winner])
    umar.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, system_module_repo=system_module_repo, user_module_access_repo=umar)

    result = await svc.apply_module(1, ModuleCode.DIET_LOG)

    mock_db.rollback.assert_awaited_once()
    mock_db.commit.assert_not_awaited()
    assert result.status == ModuleAccessStatus.ACTIVE
    assert "無需重複申請" in result.detail


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_concurrent_first_insert_race_will_return_pending_winner(
    mock_db: AsyncMock,
) -> None:
    """M-SP2-B02-01：首次無 row 時並行 INSERT，另一筆 User apply 先勝出時應回其 PENDING 結果而非 500。"""
    module = SimpleNamespace(id=10, is_active=True, code=ModuleCode.DIET_LOG)
    winner = SimpleNamespace(id=99, status=ModuleAccessStatus.PENDING)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(side_effect=[None, winner])
    umar.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, system_module_repo=system_module_repo, user_module_access_repo=umar)

    result = await svc.apply_module(1, ModuleCode.DIET_LOG)

    mock_db.rollback.assert_awaited_once()
    mock_db.commit.assert_not_awaited()
    assert result.status == ModuleAccessStatus.PENDING
    assert "審核中" in result.detail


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
    umar.reapply_if_status_unchanged.assert_not_awaited()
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
    umar.reapply_if_status_unchanged.assert_not_awaited()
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
    umar.reapply_if_status_unchanged = AsyncMock(return_value=True)
    svc = _svc(mock_db, system_module_repo=system_module_repo, user_module_access_repo=umar)

    result = await svc.apply_module(1, ModuleCode.DIET_LOG)

    umar.create.assert_not_awaited()
    umar.reapply_if_status_unchanged.assert_awaited_once_with(
        user_id=1,
        module_id=10,
        expected_status=ModuleAccessStatus.REJECTED,
    )
    mock_db.commit.assert_awaited_once()
    assert result.status == ModuleAccessStatus.PENDING
    assert "重新送出" in result.detail


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_module_given_concurrent_admin_grant_will_keep_active(mock_db: AsyncMock) -> None:
    """apply_module：條件更新失敗時重新讀取，不覆寫 Admin 已核准的 ACTIVE。"""
    module = SimpleNamespace(id=10, is_active=True, code=ModuleCode.DIET_LOG)
    existing = SimpleNamespace(id=88, status=ModuleAccessStatus.REJECTED)
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_by_code = AsyncMock(return_value=module)
    umar = AsyncMock(spec=UserModuleAccessRepository)
    umar.get_record = AsyncMock(return_value=existing)
    umar.reapply_if_status_unchanged = AsyncMock(return_value=False)

    async def refresh_as_active(instance: SimpleNamespace) -> None:
        instance.status = ModuleAccessStatus.ACTIVE

    umar.refresh = AsyncMock(side_effect=refresh_as_active)
    svc = _svc(mock_db, system_module_repo=system_module_repo, user_module_access_repo=umar)

    result = await svc.apply_module(1, ModuleCode.DIET_LOG)

    umar.refresh.assert_awaited_once_with(existing)
    mock_db.commit.assert_not_awaited()
    assert result.status == ModuleAccessStatus.ACTIVE
    assert "無需重複申請" in result.detail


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


@pytest.mark.unit
def test_merge_preferences_given_food_recommendation_will_replace_leaf_and_keep_other_modules() -> None:
    """_merge_preferences：food_recommendation 清單與營養素設定整包替換，未送的 key 與其他模組不變。"""
    current = {
        "version": 1,
        "diet_log": {"search_keywords": ["雞胸肉"]},
        "note": {"tag_shortcuts": ["讀書"]},
        "food_recommendation": {
            "calories": {"mode": "target", "lower_tolerance_pct": 20, "upper_tolerance_pct": 20},
            "vendor_ids": [1, 2],
            "exclude_allergens": ["milk"],
        },
    }
    patch = {
        "food_recommendation": {
            "calories": {"mode": "unlimited"},
            "vendor_ids": [3],
        }
    }
    validated = UserPreferences.model_validate(_merge_preferences(current, patch))

    assert validated.diet_log is not None
    assert validated.diet_log.search_keywords == ["雞胸肉"]
    assert validated.note is not None
    assert validated.note.tag_shortcuts == ["讀書"]
    assert validated.food_recommendation is not None
    assert validated.food_recommendation.vendor_ids == [3]
    assert validated.food_recommendation.exclude_allergens == ["milk"]
    assert validated.food_recommendation.calories is not None
    assert validated.food_recommendation.calories.mode == "unlimited"
    assert validated.food_recommendation.calories.lower_tolerance_pct is None
