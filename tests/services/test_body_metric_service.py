# tests/services/test_body_metric_service.py
"""BodyMetricService 單元測試（計算邏輯與 CRUD 分支，Repository／Session 為 mock）。"""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import Result
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.schemas.body_metric_schema import (
    BodyMetricCreate,
    BodyMetricLatestParams,
    BodyMetricSearchParams,
    BodyMetricUpdate,
)
from app.features.health.services import BodyMetricService
from app.features.health.types import BodyMetricProfileContext
from app.shared.base_schema import PageData
from app.shared.constants import ActivityLevel, BodyGoalType, Gender, RoleName
from app.shared.numeric import decimal_round
from app.shared.security import TokenUser
from tests.support.sqlalchemy_stubs import stub_begin_nested


def _body_metric_update_weight_only(weight: Decimal) -> BodyMetricUpdate:
    """僅更新體重：用 model_validate 避免對其他欄位帶入 None（否則會被當成要清空）。"""
    return BodyMetricUpdate.model_validate({"weight": weight})


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


class _ClientUuidUniqueViolationError(Exception):
    """模擬 asyncpg 回報的 client_uuid 唯一索引違反，附上可辨識的 constraint_name（比照
    tests/core/test_database_error_redaction.py 的 `_UniqueViolationError` 慣例）。"""

    constraint_name = "ix_body_metric_logs_client_uuid"


def _raise_db_client_uuid_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, _ClientUuidUniqueViolationError("duplicate"))


def test_body_metric_update_schema_given_update_payload_will_have_no_record_date() -> None:
    """BodyMetricUpdate：PATCH 不可變更 record_date。"""
    assert "record_date" not in BodyMetricUpdate.model_fields


@pytest.mark.unit
def test_calculate_tdee_given_result_beyond_numeric_capacity_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    svc = BodyMetricService(mock_db, AsyncMock(spec=BodyMetricLogRepository))

    with pytest.raises(BusinessError, match="計算結果超出可儲存範圍"):
        svc._calculate_tdee(
            weight=Decimal("100000"),
            height=Decimal("175"),
            age=30,
            gender="M",
            activity_level=ActivityLevel.SEDENTARY,
        )


def _fake_metric_log(**kwargs: object) -> SimpleNamespace:
    """BodyMetricRead.model_validate 可用的假紀錄。"""
    defaults: dict[str, object] = {
        "id": 1,
        "user_id": 1,
        "client_uuid": uuid4(),
        "record_date": date(2026, 4, 1),
        "weight": Decimal("70"),
        "height": Decimal("175"),
        "body_fat": None,
        "activity_level": ActivityLevel.MODERATE.value,
        "bmr": Decimal("1700"),
        "tdee": Decimal("2400"),
        "goal_type": BodyGoalType.MAINTAIN.value,
        "calorie_offset": 0,
        "target_calories": Decimal("2400"),
        "updated_at": datetime(2026, 4, 1, tzinfo=UTC),
        "deleted_at": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _profile_context(
    *,
    gender: Gender | None = Gender.MALE,
    birthday: date | None = date(1990, 5, 20),
) -> BodyMetricProfileContext:
    return BodyMetricProfileContext(
        gender=gender,
        birthday=birthday,
        goal_type=BodyGoalType.MAINTAIN,
        calorie_offset=0,
    )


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
def test_calculate_age_given_birthday_on_record_date_will_return_zero() -> None:
    svc = BodyMetricService(AsyncMock(spec=AsyncSession), AsyncMock(spec=BodyMetricLogRepository))
    birthday = date(2026, 4, 1)

    assert svc._calculate_age(birthday, as_of=birthday) == 0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_metric_data_given_past_target_date_will_use_age_at_that_date(mock_db: AsyncMock) -> None:
    """_process_metric_data：補登舊日期時 BMR 依紀錄日年齡計算，而非今天年齡。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    svc = BodyMetricService(mock_db, repo)
    profile = _profile_context(birthday=date(1990, 6, 15))
    data: dict = {"weight": 70.0, "height": 175.0, "activity_level": ActivityLevel.MODERATE.value}
    out_past = await svc._process_metric_data(1, profile, dict(data), date(2020, 1, 1))
    out_today = await svc._process_metric_data(1, profile, dict(data), date(2026, 6, 30))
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
    data: dict = {"weight": 70.0, "height": 175.0, "activity_level": ActivityLevel.MODERATE.value}
    out = await svc._process_metric_data(1, _profile_context(gender=None, birthday=None), data, date(2026, 4, 1))
    assert out["bmr"] is None
    assert out["tdee"] is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_metric_data_given_incomplete_profile_will_clear_bmr_tdee(mock_db: AsyncMock) -> None:
    """_process_metric_data：profile 缺 gender 或 birthday 時不計算 BMR/TDEE。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    svc = BodyMetricService(mock_db, repo)
    data: dict = {"weight": 70.0, "height": 175.0, "activity_level": ActivityLevel.MODERATE.value}
    out = await svc._process_metric_data(1, _profile_context(gender=None), data, date(2026, 4, 1))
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
    data: dict = {"weight": 72.0}
    out = await svc._process_metric_data(1, _profile_context(), data, date(2026, 4, 1))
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
    data: dict = {"weight": 70.0}
    out = await svc._process_metric_data(1, _profile_context(), data, date(2026, 4, 1))
    assert out["bmr"] is None
    assert out["tdee"] is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_duplicate_date_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_log：該日已有紀錄時拋 ConflictError。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=_fake_metric_log())
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)

    svc = BodyMetricService(mock_db, repo)
    body = BodyMetricCreate(
        weight=Decimal("70"),
        record_date=date(2026, 4, 1),
        height=Decimal("175"),
        body_fat=None,
        activity_level=ActivityLevel.MODERATE,
    )
    with pytest.raises(ConflictError, match="該日期已存在"):
        await svc.create_log(1, _profile_context(), body)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_new_date_will_commit_and_return_read(mock_db: AsyncMock) -> None:
    """create_log：日期可用時建立紀錄、commit 並回傳 BodyMetricRead。"""
    stub_begin_nested(mock_db)
    created = _fake_metric_log()
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=None)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    repo.create = AsyncMock(return_value=created)

    svc = BodyMetricService(mock_db, repo)
    body = BodyMetricCreate(
        weight=Decimal("70"),
        record_date=date(2026, 4, 2),
        height=Decimal("175"),
        body_fat=None,
        activity_level=ActivityLevel.MODERATE,
    )
    out = await svc.create_log(1, _profile_context(), body)

    mock_db.commit.assert_awaited_once()
    assert out.id == 1
    assert out.weight == Decimal("70")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_uncommitted_given_valid_input_will_flush_without_commit(mock_db: AsyncMock) -> None:
    stub_begin_nested(mock_db)
    created = _fake_metric_log()
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=None)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    repo.create = AsyncMock(return_value=created)
    body = BodyMetricCreate.model_validate(
        {
            "record_date": "2026-04-02",
            "weight": 70,
            "height": 175,
            "activity_level": "moderate",
        }
    )

    result = await BodyMetricService(mock_db, repo)._create_log_uncommitted(1, _profile_context(), body)

    assert result is created
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_uncommitted_given_existing_client_uuid_will_return_existing_without_create(
    mock_db: AsyncMock,
) -> None:
    """離線同步冪等鍵：重送同一個 client_uuid 直接回傳既有列，不重複建立、不查日期唯一性。"""
    existing = _fake_metric_log()
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=existing)
    body = BodyMetricCreate.model_validate(
        {
            "record_date": "2026-04-02",
            "weight": 70,
            "height": 175,
            "activity_level": "moderate",
        }
    )

    result = await BodyMetricService(mock_db, repo)._create_log_uncommitted(1, _profile_context(), body)

    assert result is existing
    repo.create.assert_not_awaited()
    repo.get_by_date.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_uncommitted_given_same_date_row_with_same_client_uuid_will_return_existing(
    mock_db: AsyncMock,
) -> None:
    """併發重送：UUID 查詢落空後同日列才被 commit，且 client_uuid 相同 → 冪等回傳既有列而非 409。"""
    body = BodyMetricCreate.model_validate(
        {
            "record_date": "2026-04-02",
            "weight": 70,
            "height": 175,
            "activity_level": "moderate",
        }
    )
    existing = _fake_metric_log(client_uuid=body.client_uuid, record_date=date(2026, 4, 2))
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    repo.get_by_date = AsyncMock(return_value=existing)

    result = await BodyMetricService(mock_db, repo)._create_log_uncommitted(1, _profile_context(), body)

    assert result is existing
    repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_uncommitted_given_same_date_row_with_other_client_uuid_will_raise_conflict(
    mock_db: AsyncMock,
) -> None:
    """同日列的 client_uuid 不同 → 仍為真正的同日重複，維持 409。"""
    body = BodyMetricCreate.model_validate(
        {
            "record_date": "2026-04-02",
            "weight": 70,
            "height": 175,
            "activity_level": "moderate",
        }
    )
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    repo.get_by_date = AsyncMock(return_value=_fake_metric_log(client_uuid=uuid4()))

    with pytest.raises(ConflictError, match="該日期已存在"):
        await BodyMetricService(mock_db, repo)._create_log_uncommitted(1, _profile_context(), body)

    repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_uncommitted_given_race_then_client_uuid_lookup_hit_will_return_existing(
    mock_db: AsyncMock,
) -> None:
    """DB unique 違反後以 client_uuid 回查命中：代表併發重送已成功，冪等回傳既有列而非拋 Conflict。"""
    stub_begin_nested(mock_db)
    existing = _fake_metric_log()
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=None)
    repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, existing])
    repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    body = BodyMetricCreate.model_validate(
        {
            "record_date": "2026-04-02",
            "weight": 70,
            "height": 175,
            "activity_level": "moderate",
        }
    )

    result = await BodyMetricService(mock_db, repo)._create_log_uncommitted(1, _profile_context(), body)

    assert result is existing
    assert repo.get_by_user_and_client_uuid.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_record_before_birthday_will_reject_without_write(mock_db: AsyncMock) -> None:
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=None)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    body = BodyMetricCreate(
        weight=Decimal("70"),
        height=Decimal("175"),
        body_fat=None,
        activity_level=ActivityLevel.MODERATE,
        record_date=date(2026, 4, 1),
    )

    with pytest.raises(BusinessError, match="測量日期不可早於生日"):
        await BodyMetricService(mock_db, repo).create_log(
            1,
            _profile_context(birthday=date(2026, 4, 2)),
            body,
        )

    repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_wrapped_unique_race_will_raise_conflict(mock_db: AsyncMock) -> None:
    """fast precheck後撞DB unique時，race loser應回Conflict而非DatabaseError。"""
    stub_begin_nested(mock_db)
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=None)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    body = BodyMetricCreate(
        weight=Decimal("70"),
        height=Decimal("175"),
        body_fat=None,
        activity_level=ActivityLevel.MODERATE,
        record_date=date(2026, 4, 1),
    )

    with pytest.raises(ConflictError, match="該日期已存在"):
        await BodyMetricService(mock_db, repo).create_log(1, _profile_context(), body)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_client_uuid_collision_across_users_will_raise_distinct_conflict(
    mock_db: AsyncMock,
) -> None:
    """client_uuid 全站唯一，跨使用者碰撞時 owner-scope 回查落空：應精準回報用戶端識別碼衝突，
    不誤判為同日重複。"""
    stub_begin_nested(mock_db)
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=None)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    repo.create = AsyncMock(side_effect=_raise_db_client_uuid_violation)
    body = BodyMetricCreate(
        weight=Decimal("70"),
        height=Decimal("175"),
        body_fat=None,
        activity_level=ActivityLevel.MODERATE,
        record_date=date(2026, 4, 1),
    )

    with pytest.raises(ConflictError, match="用戶端識別碼衝突"):
        await BodyMetricService(mock_db, repo).create_log(1, _profile_context(), body)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_non_integrity_database_error_will_propagate(mock_db: AsyncMock) -> None:
    """非constraint DB failure不得被誤報成同日衝突。"""
    stub_begin_nested(mock_db)
    db_error = DatabaseError()
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_date = AsyncMock(return_value=None)
    repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    repo.create = AsyncMock(side_effect=db_error)
    body = BodyMetricCreate(
        weight=Decimal("70"),
        height=Decimal("175"),
        body_fat=None,
        activity_level=ActivityLevel.MODERATE,
        record_date=date(2026, 4, 1),
    )

    with pytest.raises(DatabaseError) as exc_info:
        await BodyMetricService(mock_db, repo).create_log(1, _profile_context(), body)

    assert exc_info.value is db_error
    mock_db.commit.assert_not_awaited()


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
async def test_get_latest_log_given_omitted_date_will_use_taipei_today(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """省略as_of_date時，Service仍須用台北今日限制latest query。"""
    expected_today = date(2026, 7, 19)
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_latest_log = AsyncMock(return_value=_fake_metric_log())
    monkeypatch.setattr(
        "app.features.health.services.body_metric_service.today_tpe",
        lambda: expected_today,
    )

    await BodyMetricService(mock_db, repo).get_latest_log(1, BodyMetricLatestParams())

    repo.get_latest_log.assert_awaited_once_with(user_id=1, before_date=expected_today)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_missing_log_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_log：log_id 不存在時拋 NotFoundError。"""
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=None)
    repo.get_by_id = AsyncMock(return_value=None)

    svc = BodyMetricService(mock_db, repo)
    with pytest.raises(NotFoundError, match="找不到該紀錄"):
        await svc.update_log(
            99,
            1,
            _body_metric_update_weight_only(Decimal("70")),
            _profile_context(),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_other_user_non_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """update_log：紀錄屬於他人且非管理員時拋 AccessDeniedError。"""
    log = _fake_metric_log()
    log.user_id = 2
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=None)
    repo.get_by_id = AsyncMock(return_value=log)

    svc = BodyMetricService(mock_db, repo)
    with pytest.raises(AccessDeniedError, match="無權修改"):
        await svc.update_log(
            1,
            1,
            _body_metric_update_weight_only(Decimal("71")),
            _profile_context(),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_same_values_will_return_and_commit_once(mock_db: AsyncMock) -> None:
    """public Service write即使無欄位差異，仍只完成一次transaction boundary。"""
    log = _fake_metric_log()
    log.user_id = 1
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=log)

    svc = BodyMetricService(mock_db, repo)
    out = await svc.update_log(
        1,
        1,
        _body_metric_update_weight_only(Decimal("70")),
        _profile_context(),
    )

    mock_db.commit.assert_awaited_once()
    assert out.weight == Decimal("70")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_uncommitted_given_same_value_will_not_commit(mock_db: AsyncMock) -> None:
    locked = _fake_metric_log()
    locked.user_id = 1
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=locked)

    result = await BodyMetricService(mock_db, repo)._update_log_uncommitted(
        1,
        1,
        _body_metric_update_weight_only(Decimal("70")),
        _profile_context(),
    )

    assert result is locked
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_admin_editing_others_record_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """update_log：管理員亦不可修改他人紀錄。"""
    log = _fake_metric_log()
    log.user_id = 2
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=None)
    repo.get_by_id = AsyncMock(return_value=log)

    svc = BodyMetricService(mock_db, repo)
    with pytest.raises(AccessDeniedError, match="無權修改"):
        await svc.update_log(
            1,
            1,
            _body_metric_update_weight_only(Decimal("69")),
            _profile_context(),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_weight_change_will_recalculate_and_commit(mock_db: AsyncMock) -> None:
    """update_log：變更體重等影響 TDEE 的欄位時會重跑 _process_metric_data、update 並 commit。"""
    log = _fake_metric_log()
    log.user_id = 1
    updated = _fake_metric_log(weight=Decimal("68"), bmr=Decimal("1600"), tdee=Decimal("2200"))
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=log)
    repo.update = AsyncMock(return_value=updated)

    svc = BodyMetricService(mock_db, repo)
    out = await svc.update_log(
        1,
        1,
        _body_metric_update_weight_only(Decimal("68")),
        _profile_context(),
    )

    mock_db.commit.assert_awaited_once()
    assert out.weight == Decimal("68")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_fresh_locked_height_will_preserve_it_when_weight_changes(mock_db: AsyncMock) -> None:
    """PATCH須從locked fresh row合併，不能以鎖前height組成full derived update。"""
    locked = _fake_metric_log(weight=Decimal("70"), height=Decimal("180"))
    locked.user_id = 1
    updated = _fake_metric_log(weight=Decimal("68"), height=Decimal("180"))
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=locked)
    repo.update = AsyncMock(return_value=updated)

    await BodyMetricService(mock_db, repo).update_log(
        1,
        1,
        _body_metric_update_weight_only(Decimal("68")),
        _profile_context(),
    )

    update_data = repo.update.await_args.args[1]
    assert update_data["weight"] == Decimal("68")
    assert update_data["height"] == Decimal("180")
    repo.get_by_user_and_id_for_update.assert_awaited_once_with(1, 1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_explicit_null_context_will_clear_metabolic_snapshot(mock_db: AsyncMock) -> None:
    log = _fake_metric_log()
    log.user_id = 1
    updated = _fake_metric_log(height=None, activity_level=None, bmr=None, tdee=None, target_calories=None)
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=log)
    repo.get_latest_log = AsyncMock(return_value=log)
    repo.update = AsyncMock(return_value=updated)
    svc = BodyMetricService(mock_db, repo)

    await svc.update_log(
        1,
        1,
        BodyMetricUpdate.model_validate({"height": None, "activity_level": None}),
        _profile_context(),
    )

    update_data = repo.update.await_args.args[1]
    assert update_data["height"] is None
    assert update_data["activity_level"] is None
    assert (update_data["bmr"], update_data["tdee"], update_data["target_calories"]) == (None, None, None)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_by_user_and_id_for_update_given_user_and_record_will_owner_scope_and_lock_row() -> None:
    db = AsyncMock(spec=AsyncSession)
    result = MagicMock(spec=Result)
    result.scalars.return_value.first.return_value = _fake_metric_log()
    db.execute = AsyncMock(return_value=result)

    await BodyMetricLogRepository(db).get_by_user_and_id_for_update(user_id=7, record_id=11)

    statement = str(db.execute.await_args.args[0])
    assert "body_metric_logs.user_id" in statement
    assert "body_metric_logs.id" in statement
    assert "FOR UPDATE" in statement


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
    """delete_log：管理員亦不可刪除他人紀錄。"""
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
    repo.soft_delete = AsyncMock(return_value=True)

    svc = BodyMetricService(mock_db, repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])
    ok = await svc.delete_log(1, user)

    assert ok is True
    mock_db.commit.assert_awaited_once()
    repo.soft_delete.assert_awaited_once_with(1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_repo_returns_false_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_log：刪除目標在競態中消失時不得 commit。"""
    log = _fake_metric_log()
    log.user_id = 1
    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_id = AsyncMock(return_value=log)
    repo.soft_delete = AsyncMock(return_value=False)
    svc = BodyMetricService(mock_db, repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(NotFoundError, match="找不到該紀錄"):
        await svc.delete_log(1, user)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_profile_plan_changed_will_preserve_historical_plan_snapshot(
    mock_db: AsyncMock,
) -> None:
    historical_goal = next(goal for goal in BodyGoalType if goal != BodyGoalType.MAINTAIN)

    log = _fake_metric_log(
        user_id=1,
        goal_type=historical_goal.value,
        calorie_offset=-500,
        target_calories=Decimal("1900"),
    )

    repo = AsyncMock(spec=BodyMetricLogRepository)
    repo.get_by_user_and_id_for_update = AsyncMock(return_value=log)

    async def update_log(
        _log_id: int,
        update_data: dict,
    ) -> SimpleNamespace:
        return _fake_metric_log(
            user_id=1,
            **update_data,
        )

    repo.update = AsyncMock(side_effect=update_log)

    current_profile = BodyMetricProfileContext(
        gender=Gender.MALE,
        birthday=date(1990, 5, 20),
        goal_type=BodyGoalType.MAINTAIN,
        calorie_offset=0,
    )

    result = await BodyMetricService(mock_db, repo).update_log(
        1,
        1,
        _body_metric_update_weight_only(Decimal("71")),
        current_profile,
    )

    update_data = repo.update.await_args.args[1]

    assert update_data["goal_type"] == historical_goal.value
    assert update_data["calorie_offset"] == -500

    expected_target = decimal_round(
        max(
            update_data["tdee"] + Decimal("-500"),
            update_data["bmr"],
        ),
        0,
    )
    assert update_data["target_calories"] == expected_target

    assert result.goal_type == historical_goal
    assert result.calorie_offset == -500
    assert result.target_calories == expected_target
