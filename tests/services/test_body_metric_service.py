# tests/services/test_body_metric_service.py
"""BodyMetricService 單元測試（計算邏輯與 CRUD 分支，Repository／Session 為 mock）。"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, ConflictError, NotFoundError
from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.schemas.body_metric_schema import (
    BodyMetricCreate,
    BodyMetricLatestParams,
    BodyMetricSearchParams,
    BodyMetricUpdate,
)
from app.features.health.services import BodyMetricService
from app.models import User
from app.shared.base_schema import PageData
from app.shared.constants import ActivityLevel, RoleName
from app.shared.security import TokenUser


def _body_metric_update_weight_only(weight: Decimal) -> BodyMetricUpdate:
    """僅更新體重：用 model_validate 避免對其他欄位帶入 None（否則會被當成要清空）。"""
    return BodyMetricUpdate.model_validate({"weight": weight})


def test_body_metric_update_schema_has_no_record_date() -> None:
    """BodyMetricUpdate：PATCH 不可變更 record_date（M-16）。"""
    assert "record_date" not in BodyMetricUpdate.model_fields


def _fake_metric_log(**kwargs: object) -> SimpleNamespace:
    """BodyMetricRead.model_validate 可用的假紀錄。"""
    defaults: dict[str, object] = {
        "id": 1,
        "record_date": date(2026, 4, 1),
        "weight": Decimal("70"),
        "height": Decimal("175"),
        "body_fat": None,
        "activity_level": ActivityLevel.MODERATE.value,
        "bmr": Decimal("1700"),
        "tdee": Decimal("2400"),
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _fake_user_with_profile(
    *,
    user_id: int = 1,
    is_admin: bool = False,
    gender: str = "M",
    birthday: date | None = date(1990, 5, 20),
) -> SimpleNamespace:
    """假使用者（含 profile），供需要 User 物件的 service 方法使用。"""
    if birthday:
        profile = SimpleNamespace(gender=gender, birthday=birthday, goal_type="maintain", calorie_offset=0)
    else:
        profile = SimpleNamespace(gender=gender, birthday=None, goal_type="maintain", calorie_offset=0)
    return SimpleNamespace(id=user_id, profile=profile, is_admin=is_admin)


def _token_user(user_id: int = 1, is_admin: bool = False) -> TokenUser:
    role = RoleName.ADMIN if is_admin else RoleName.USER
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=role, active_modules=[])


@pytest.mark.unit
def test_calculate_age_given_birthday_before_today_will_return_years() -> None:
    """_calculate_age：依生日與「今天」日期計算足歲。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = BodyMetricService(mock_db, AsyncMock(spec=BodyMetricLogRepository))
    b = date(1990, 1, 15)
    age = svc._calculate_age(b)
    assert age >= 30


@pytest.mark.unit
def test_calculate_age_given_as_of_past_date_will_use_that_date() -> None:
    """_calculate_age：as_of 指定過去日期時，年齡小於以今天計算的值。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = BodyMetricService(mock_db, AsyncMock(spec=BodyMetricLogRepository))
    birthday = date(1990, 6, 15)
    age_at_past = svc._calculate_age(birthday, as_of=date(2020, 1, 1))
    age_at_today = svc._calculate_age(birthday)
    assert age_at_past < age_at_today
    assert age_at_past == 29


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_metric_data_given_past_target_date_will_use_age_at_that_date(mock_db: AsyncMock) -> None:
    """_process_metric_data：補登舊日期時 BMR 依紀錄日年齡計算，而非今天年齡。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    svc = BodyMetricService(mock_db, repo)
    user = _fake_user_with_profile(birthday=date(1990, 6, 15))
    data: dict = {"weight": 70.0, "height": 175.0, "activity_level": ActivityLevel.MODERATE.value}
    out_past = await svc._process_metric_data(cast(User, user), dict(data), date(2020, 1, 1))
    out_today = await svc._process_metric_data(cast(User, user), dict(data), date(2026, 6, 30))
    assert out_past["bmr"] is not None
    assert out_today["bmr"] is not None
    assert out_past["bmr"] > out_today["bmr"]


@pytest.mark.unit
def test_calculate_tdee_given_male_inputs_will_return_positive_pair() -> None:
    """_calculate_tdee：男性使用 Mifflin-St Jeor 男性公式，且 TDEE 不小於 BMR。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = BodyMetricService(mock_db, AsyncMock(spec=BodyMetricLogRepository))
    bmr, tdee = svc._calculate_tdee(
        weight=Decimal("70"),
        height=Decimal("175"),
        age=30,
        gender="M",
        activity_level=ActivityLevel.MODERATE.value,
    )
    assert bmr > 0
    assert tdee >= bmr


@pytest.mark.unit
def test_calculate_tdee_given_female_inputs_will_use_female_formula() -> None:
    """_calculate_tdee：非 \"M\" 性別走女性 BMR 常數（-161）分支。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = BodyMetricService(mock_db, AsyncMock(spec=BodyMetricLogRepository))
    bmr_m, _ = svc._calculate_tdee(Decimal("70"), Decimal("175"), 30, "M", ActivityLevel.SEDENTARY.value)
    bmr_f, _ = svc._calculate_tdee(Decimal("70"), Decimal("175"), 30, "F", ActivityLevel.SEDENTARY.value)
    assert bmr_f < bmr_m


@pytest.mark.unit
def test_calculate_tdee_given_invalid_activity_level_will_fallback_to_sedentary() -> None:
    """_calculate_tdee：無法解析的 activity_level 時改套用久坐乘數。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = BodyMetricService(mock_db, AsyncMock(spec=BodyMetricLogRepository))
    _, tdee_invalid = svc._calculate_tdee(Decimal("70"), Decimal("175"), 30, "M", "not-a-real-level")
    _, tdee_sedentary = svc._calculate_tdee(Decimal("70"), Decimal("175"), 30, "M", ActivityLevel.SEDENTARY.value)
    assert tdee_invalid == tdee_sedentary


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_metric_data_given_no_profile_will_clear_bmr_tdee(mock_db: AsyncMock) -> None:
    """_process_metric_data：無 profile 時不計算 BMR/TDEE（設為 None）。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    svc = BodyMetricService(mock_db, repo)
    user = SimpleNamespace(id=1, profile=None)
    data: dict = {"weight": 70.0, "height": 175.0, "activity_level": ActivityLevel.MODERATE.value}
    out = await svc._process_metric_data(cast(User, user), data, date(2026, 4, 1))
    assert out["bmr"] is None
    assert out["tdee"] is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_metric_data_given_incomplete_profile_will_clear_bmr_tdee(mock_db: AsyncMock) -> None:
    """_process_metric_data：profile 缺 gender 或 birthday 時不計算 BMR/TDEE。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    svc = BodyMetricService(mock_db, repo)
    profile = SimpleNamespace(gender=None, birthday=date(1990, 1, 1), goal_type="maintain", calorie_offset=0)
    user = SimpleNamespace(id=1, profile=profile)
    data: dict = {"weight": 70.0, "height": 175.0, "activity_level": ActivityLevel.MODERATE.value}
    out = await svc._process_metric_data(cast(User, user), data, date(2026, 4, 1))
    assert out["bmr"] is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_metric_data_given_height_from_latest_log_will_fill_and_compute(mock_db: AsyncMock) -> None:
    """_process_metric_data：未帶 height／activity 時從上一筆紀錄繼承後再算 BMR/TDEE。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_latest_log = AsyncMock(
        return_value=SimpleNamespace(height=Decimal("180"), activity_level=ActivityLevel.LIGHT.value)
    )
    svc = BodyMetricService(mock_db, repo)
    user = _fake_user_with_profile()
    data: dict = {"weight": 72.0}
    out = await svc._process_metric_data(cast(User, user), data, date(2026, 4, 1))
    assert out["height"] == Decimal("180")
    assert out["activity_level"] == ActivityLevel.LIGHT.value
    assert out["bmr"] is not None
    assert out["tdee"] is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_metric_data_given_height_but_missing_activity_will_not_compute(mock_db: AsyncMock) -> None:
    """_process_metric_data：僅有 height、繼承後仍缺 activity_level 時不計算 BMR/TDEE。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_latest_log = AsyncMock(return_value=SimpleNamespace(height=175.0, activity_level=None))
    svc = BodyMetricService(mock_db, repo)
    user = _fake_user_with_profile()
    data: dict = {"weight": 70.0}
    out = await svc._process_metric_data(cast(User, user), data, date(2026, 4, 1))
    assert out["bmr"] is None
    assert out["tdee"] is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_duplicate_date_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_log：該日已有紀錄時拋 ConflictError。"""
    user = _fake_user_with_profile()
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=_fake_metric_log())

    svc = BodyMetricService(mock_db, repo)
    body = BodyMetricCreate(
        weight=Decimal("70"),
        record_date=date(2026, 4, 1),
        height=Decimal("175"),
        body_fat=None,
        activity_level=ActivityLevel.MODERATE,
    )
    with pytest.raises(ConflictError, match="該日期已存在"):
        await svc.create_log(cast(User, user), body)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_new_date_will_commit_and_return_read(mock_db: AsyncMock) -> None:
    """create_log：日期可用時建立紀錄、commit 並回傳 BodyMetricRead。"""
    user = _fake_user_with_profile()
    created = _fake_metric_log()
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=None)
    repo.create = AsyncMock(return_value=created)

    svc = BodyMetricService(mock_db, repo)
    body = BodyMetricCreate(
        weight=Decimal("70"),
        record_date=date(2026, 4, 2),
        height=Decimal("175"),
        body_fat=None,
        activity_level=ActivityLevel.MODERATE,
    )
    out = await svc.create_log(cast(User, user), body)

    mock_db.commit.assert_awaited_once()
    assert out.id == 1
    assert out.weight == Decimal("70")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_logs_given_repo_page_will_map_to_body_metric_read(mock_db: AsyncMock) -> None:
    """search_logs：將 Repository 分頁結果轉成 PageData[BodyMetricRead]。"""
    row = _fake_metric_log()
    page = PageData(items=[row], total=1, page=1, per_page=20, total_pages=1)
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.search_logs = AsyncMock(return_value=page)

    svc = BodyMetricService(mock_db, repo)
    params = BodyMetricSearchParams(page=1, per_page=20, start_date=None, end_date=None)
    result = await svc.search_logs(1, params)

    assert result.total == 1
    assert result.items[0].id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_log_given_no_record_will_raise_not_found(mock_db: AsyncMock) -> None:
    """get_latest_log：沒有任何紀錄時拋 NotFoundError。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_latest_log = AsyncMock(return_value=None)

    svc = BodyMetricService(mock_db, repo)
    with pytest.raises(NotFoundError, match="找不到任何身體數據紀錄"):
        await svc.get_latest_log(1, BodyMetricLatestParams(as_of_date=None))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_log_given_record_will_return_read(mock_db: AsyncMock) -> None:
    """get_latest_log：有紀錄時回傳 BodyMetricRead。"""
    row = _fake_metric_log()
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_latest_log = AsyncMock(return_value=row)

    svc = BodyMetricService(mock_db, repo)
    out = await svc.get_latest_log(1, BodyMetricLatestParams(as_of_date=date(2026, 4, 1)))
    assert out.id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_missing_log_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_log：log_id 不存在時拋 NotFoundError。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=None)

    svc = BodyMetricService(mock_db, repo)
    with pytest.raises(NotFoundError, match="找不到該紀錄"):
        await svc.update_log(
            99, _token_user(), _body_metric_update_weight_only(Decimal("70")), cast(User, _fake_user_with_profile())
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_other_user_non_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """update_log：紀錄屬於他人且非管理員時拋 AccessDeniedError。"""
    log = _fake_metric_log()
    log.user_id = 2
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=log)

    svc = BodyMetricService(mock_db, repo)
    with pytest.raises(AccessDeniedError, match="無權修改"):
        await svc.update_log(
            1,
            _token_user(user_id=1, is_admin=False),
            _body_metric_update_weight_only(Decimal("71")),
            cast(User, _fake_user_with_profile(user_id=1)),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_same_values_will_return_without_commit(mock_db: AsyncMock) -> None:
    """update_log：欄位與原值相同（無實際變更）時直接回傳、不 commit。"""
    log = _fake_metric_log()
    log.user_id = 1
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=log)

    svc = BodyMetricService(mock_db, repo)
    out = await svc.update_log(
        1,
        _token_user(user_id=1),
        _body_metric_update_weight_only(Decimal("70")),
        cast(User, _fake_user_with_profile(user_id=1)),
    )

    mock_db.commit.assert_not_awaited()
    assert out.weight == Decimal("70")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_admin_editing_others_record_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """update_log：管理員亦不可修改他人紀錄（M-15）。"""
    log = _fake_metric_log()
    log.user_id = 2
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=log)

    svc = BodyMetricService(mock_db, repo)
    with pytest.raises(AccessDeniedError, match="無權修改"):
        await svc.update_log(
            1,
            _token_user(user_id=1, is_admin=True),
            _body_metric_update_weight_only(Decimal("69")),
            cast(User, _fake_user_with_profile(user_id=1, is_admin=True)),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_weight_change_will_recalculate_and_commit(mock_db: AsyncMock) -> None:
    """update_log：變更體重等影響 TDEE 的欄位時會重跑 _process_metric_data、update 並 commit。"""
    log = _fake_metric_log()
    log.user_id = 1
    updated = _fake_metric_log(weight=Decimal("68"), bmr=Decimal("1600"), tdee=Decimal("2200"))
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=log)
    repo.update = AsyncMock(return_value=updated)

    svc = BodyMetricService(mock_db, repo)
    out = await svc.update_log(
        1,
        _token_user(user_id=1),
        _body_metric_update_weight_only(Decimal("68")),
        cast(User, _fake_user_with_profile(user_id=1)),
    )

    mock_db.commit.assert_awaited_once()
    assert out.weight == Decimal("68")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_log：紀錄不存在時拋 NotFoundError。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=None)

    svc = BodyMetricService(mock_db, repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])
    with pytest.raises(NotFoundError, match="找不到該紀錄"):
        await svc.delete_log(99, user)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_other_user_non_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """delete_log：非擁有者且非 admin 時拋 AccessDeniedError。"""
    log = _fake_metric_log()
    log.user_id = 2
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=log)

    svc = BodyMetricService(mock_db, repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])
    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_log(1, user)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_admin_deleting_others_record_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """delete_log：管理員亦不可刪除他人紀錄（M-15）。"""
    log = _fake_metric_log()
    log.user_id = 2
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=log)

    svc = BodyMetricService(mock_db, repo)
    admin = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.ADMIN, active_modules=[])
    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_log(1, admin)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_owner_will_delete_and_commit(mock_db: AsyncMock) -> None:
    """delete_log：擁有者本人可刪除，並 commit 回傳 True。"""
    log = _fake_metric_log()
    log.user_id = 1
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=log)
    repo.delete = AsyncMock(return_value=None)

    svc = BodyMetricService(mock_db, repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])
    ok = await svc.delete_log(1, user)

    assert ok is True
    mock_db.commit.assert_awaited_once()
    repo.delete.assert_awaited_once_with(1)
