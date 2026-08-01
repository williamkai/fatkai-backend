# tests/services/test_diet_log_service.py
"""DietLogService 單元測試（營養計算、Fork、CRUD；Repository／Session 為 mock）。"""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.types import AccessDeniedError, BusinessError, DatabaseError, NotFoundError
from app.features.nutrition.repositories import DietLogRepository, FoodItemRepository
from app.features.nutrition.schemas.diet_log_schema import (
    DailySummary,
    DietLogAnalyticsDailyRow,
    DietLogCreate,
    DietLogSearchParams,
    DietLogSummaryParams,
    DietLogUpdate,
)
from app.features.nutrition.services import DietLogService
from app.models import DietLog, FoodItem
from app.shared.base_schema import PageData
from app.shared.constants import MealType, RoleName
from app.shared.security import TokenUser


def _food_item(**kwargs: object) -> FoodItem:
    """建立僅供屬性讀取的 FoodItem 實例（供 _fork_food 與 inspect 使用）。"""
    f = FoodItem()
    defaults: dict[str, object] = {
        "id": 1,
        "parent_id": None,
        "name": "測試飯",
        "brand": "品牌",
        "description": None,
        "serving_amount": 1.0,
        "serving_unit": "份",
        "total_servings": 1.0,
        "calories": 100.0,
        "protein": 10.0,
        "fat": 5.0,
        "saturated_fat": None,
        "trans_fat": None,
        "carbohydrates": 20.0,
        "sugar": None,
        "fiber": None,
        "sodium": 50.0,
        "is_public": True,
        "creator_id": 1,
        "last_editor_id": 1,
    }
    for k, v in {**defaults, **kwargs}.items():
        setattr(f, k, v)
    return f


def _diet_log_row(**kwargs: object) -> DietLog:
    """建立 DietLog 實例供 DietLogRead.model_validate。"""
    d = DietLog()
    now = datetime(2026, 4, 1, 12, 0, 0, tzinfo=UTC)
    defaults: dict[str, object] = {
        "id": 1,
        "user_id": 1,
        "food_item_id": 10,
        "meal_type": MealType.LUNCH.value,
        "record_at": now,
        "serving_count": 1.0,
        "snapshot_food_name": "飯",
        "snapshot_brand": "品牌",
        "snapshot_unit": "份",
        "logged_calories": 100.0,
        "logged_protein": 10.0,
        "logged_fat": 5.0,
        "logged_carbs": 20.0,
        "logged_sodium": 50.0,
        "client_uuid": uuid4(),
        "updated_at": now,
    }
    for k, v in {**defaults, **kwargs}.items():
        setattr(d, k, v)
    return d


def _daily_summary_row(**kwargs: object) -> SimpleNamespace:
    """DailySummary 用假資料。"""
    base: dict[str, object] = {
        "target_date": date(2026, 4, 1),
        "total_calories": 500.0,
        "total_protein": 30.0,
        "total_fat": 20.0,
        "total_carbohydrates": 60.0,
        "total_sodium": 100.0,
        "record_count": 3,
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


def _analytics_daily(target_date: date, value: Decimal) -> DietLogAnalyticsDailyRow:
    return DietLogAnalyticsDailyRow(
        target_date=target_date,
        total_calories=value,
        total_protein=value,
        total_fat=value,
        total_carbohydrates=value,
        total_sodium=value,
    )


def _stub_begin_nested(mock_db: AsyncMock) -> None:
    """模擬 SAVEPOINT，供 _fork_food 的 begin_nested 路徑使用。"""
    nested = AsyncMock()
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=None)
    mock_db.begin_nested = MagicMock(return_value=nested)


def _svc(mock_db: AsyncMock, **repos: AsyncMock) -> DietLogService:
    _stub_begin_nested(mock_db)
    return DietLogService(
        mock_db,
        repos.get("diet_log_repo") or AsyncMock(spec=DietLogRepository),
        repos.get("food_item_repo") or AsyncMock(spec=FoodItemRepository),
    )


@pytest.mark.unit
def test_diet_log_update_schema_strips_explicit_null_serving_count() -> None:
    """DietLogUpdate：explicit null 的 serving_count 剝除後視同 omit（M-17）。"""
    parsed = DietLogUpdate.model_validate({"serving_count": None})
    assert "serving_count" not in parsed.model_dump(exclude_unset=True)


@pytest.mark.unit
def test_calculate_nutrients_given_serving_count_will_scale_macros() -> None:
    """_calculate_nutrients：依份數放大各營養素；鈉有值時一併放大。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db)
    food = cast(FoodItem, SimpleNamespace(calories=100.0, protein=10.0, fat=5.0, carbohydrates=20.0, sodium=50.0))
    out = svc._calculate_nutrients(Decimal("2"), food)
    assert out["logged_calories"] == Decimal("200.0")
    assert out["logged_protein"] == Decimal("20.0")
    assert out["logged_sodium"] == Decimal("100")


@pytest.mark.unit
def test_calculate_nutrients_given_null_sodium_will_use_zero() -> None:
    """_calculate_nutrients：食物鈉為 None 時以 0 計算 logged_sodium。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db)
    food = cast(FoodItem, SimpleNamespace(calories=100.0, protein=10.0, fat=5.0, carbohydrates=20.0, sodium=None))
    out = svc._calculate_nutrients(Decimal("2"), food)
    assert out["logged_sodium"] == Decimal("0")


@pytest.mark.unit
def test_calculate_nutrients_given_product_beyond_capacity_will_raise_business_error() -> None:
    """_calculate_nutrients：營養素乘積超出 Snapshot Numeric 時回 typed client error。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db)
    food = cast(
        FoodItem,
        SimpleNamespace(calories=Decimal("999999999.9"), protein=0, fat=0, carbohydrates=0, sodium=0),
    )

    with pytest.raises(BusinessError, match="超出可儲存範圍"):
        svc._calculate_nutrients(Decimal("2"), food)


@pytest.mark.unit
def test_build_stats_given_positive_tie_will_round_all_fields_half_up(mock_db: AsyncMock) -> None:
    svc = _svc(mock_db)

    stats = svc._build_stats([_analytics_daily(date(2026, 4, 1), Decimal("0.025"))])

    assert stats.avg_calories_per_logged_day == Decimal("0.03")
    assert stats.avg_protein_per_logged_day == Decimal("0.03")
    assert stats.avg_fat_per_logged_day == Decimal("0.03")
    assert stats.avg_carbohydrates_per_logged_day == Decimal("0.03")
    assert stats.avg_sodium_per_logged_day == Decimal("0.03")


@pytest.mark.unit
def test_build_stats_given_negative_tie_will_round_away_from_zero(mock_db: AsyncMock) -> None:
    svc = _svc(mock_db)

    stats = svc._build_stats([_analytics_daily(date(2026, 4, 1), Decimal("-0.025"))])

    assert stats.avg_calories_per_logged_day == Decimal("-0.03")


@pytest.mark.unit
def test_build_month_given_third_average_will_use_decimal_half_up(mock_db: AsyncMock) -> None:
    svc = _svc(mock_db)
    daily = [
        _analytics_daily(date(2026, 4, 1), Decimal("0")),
        _analytics_daily(date(2026, 4, 2), Decimal("0")),
        _analytics_daily(date(2026, 4, 3), Decimal("1")),
    ]

    buckets = svc._build_by_month(date(2026, 4, 1), date(2026, 4, 3), daily)

    assert buckets[0].avg_calories_per_logged_day == Decimal("0.33")
    assert buckets[0].avg_sodium_per_logged_day == Decimal("0.33")
    assert buckets[0].log_coverage_ratio == 1.0
    assert isinstance(buckets[0].model_dump(mode="json")["avg_calories_per_logged_day"], float)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_authorized_food_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """_get_authorized_food：食物不存在時拋 NotFoundError。"""
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, food_item_repo=food_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(NotFoundError, match="找不到該食物"):
        await svc._get_authorized_food(99, user)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_authorized_food_given_public_food_will_return(mock_db: AsyncMock) -> None:
    """_get_authorized_food：公開食物任何登入使用者皆可讀取。"""
    food = _food_item(is_public=True, creator_id=999)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_item_repo=food_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    got = await svc._get_authorized_food(1, user)
    assert got.id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_authorized_food_given_private_owner_will_return(mock_db: AsyncMock) -> None:
    """_get_authorized_food：私人食物且為建立者可讀取。"""
    food = _food_item(is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_item_repo=food_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    got = await svc._get_authorized_food(1, user)
    assert got.creator_id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_authorized_food_given_private_other_user_admin_will_raise_access_denied(
    mock_db: AsyncMock,
) -> None:
    """普通 Diet API 不因 Admin 身分放寬私人食物 owner scope。"""
    food = _food_item(is_public=False, creator_id=2)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_item_repo=food_repo)
    user = TokenUser(user_id=9, user_uuid="u", jti="test-jti", role_name=RoleName.ADMIN, active_modules=[])

    with pytest.raises(AccessDeniedError, match="無權查看"):
        await svc._get_authorized_food(1, user)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_authorized_food_given_private_other_user_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """_get_authorized_food：私人食物且非建立者、非管理員時拋 AccessDeniedError。"""
    food = _food_item(is_public=False, creator_id=2)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_item_repo=food_repo)
    user = TokenUser(user_id=3, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(AccessDeniedError, match="無權查看"):
        await svc._get_authorized_food(1, user)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_given_original_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """_fork_food：原始食物不存在時拋 NotFoundError。"""
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=None)
    svc = _svc(mock_db, food_item_repo=food_repo)

    with pytest.raises(NotFoundError, match="找不到該食物"):
        await svc._fork_food(food_id=1, user_id=1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_given_private_own_will_return_same_instance(mock_db: AsyncMock) -> None:
    """_fork_food：已是本人私有食物時直接回傳，不另建 Fork。"""
    mine = _food_item(id=5, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=mine)
    svc = _svc(mock_db, food_item_repo=food_repo)

    got = await svc._fork_food(food_id=5, user_id=1)

    assert got.id == 5
    food_repo.get_forked_item.assert_not_awaited()
    food_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_given_private_other_user_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """_fork_food：他人私人食物時拋 AccessDeniedError（IDOR 防護）。"""
    others_private = _food_item(id=5, is_public=False, creator_id=99)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=others_private)
    svc = _svc(mock_db, food_item_repo=food_repo)

    with pytest.raises(AccessDeniedError, match="您無權使用此私人食物"):
        await svc._fork_food(food_id=5, user_id=1)

    food_repo.get_forked_item.assert_not_awaited()
    food_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_given_existing_fork_will_return_fork(mock_db: AsyncMock) -> None:
    """_fork_food：已 Fork 過則回傳既有私有複本，不重複建立。"""
    public_src = _food_item(id=10, is_public=True, creator_id=999)
    forked = _food_item(id=20, parent_id=10, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=forked)
    svc = _svc(mock_db, food_item_repo=food_repo)

    got = await svc._fork_food(food_id=10, user_id=1)

    assert got.id == 20
    food_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_given_public_no_fork_yet_will_clone_and_create(mock_db: AsyncMock) -> None:
    """_fork_food：公開庫食物首次引用時複製為私有並 create。"""
    public_src = _food_item(id=10, is_public=True, creator_id=999)
    new_fork = _food_item(id=30, parent_id=10, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(return_value=new_fork)
    svc = _svc(mock_db, food_item_repo=food_repo)

    got = await svc._fork_food(food_id=10, user_id=1)

    assert got.id == 30
    food_repo.create.assert_awaited_once()
    call_data = food_repo.create.await_args[0][0]
    assert call_data["parent_id"] == 10
    assert call_data["is_public"] is False
    assert call_data["creator_id"] == 1


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_given_integrity_error_will_return_existing_fork(mock_db: AsyncMock) -> None:
    """_fork_food：併發 UNIQUE 衝突時冪等回傳既有 fork（M-11）。"""
    public_src = _food_item(id=10, is_public=True, creator_id=999)
    forked = _food_item(id=20, parent_id=10, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    food_repo.get_forked_item_for_update = AsyncMock(side_effect=[None, forked])
    food_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, food_item_repo=food_repo)

    got = await svc._fork_food(food_id=10, user_id=1)

    assert got.id == 20
    assert food_repo.get_forked_item_for_update.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_prepare_log_data_uses_rounded_serving_count_for_nutrients(mock_db: AsyncMock) -> None:
    """_prepare_log_data：儲存與營養計算共用 round 至 2 位小數的 serving_count（M-17）。"""
    forked = _food_item(
        id=20,
        calories=77.7,
        protein=10.0,
        fat=5.0,
        carbohydrates=20.0,
        sodium=50.0,
    )
    captured: dict[str, object] = {}

    async def _capture_create(data: dict[str, object]) -> DietLog:
        captured.update(data)
        return _diet_log_row(id=1, food_item_id=20)

    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=_food_item(id=10, is_public=True, creator_id=999))
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(return_value=forked)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    diet_repo.create = AsyncMock(side_effect=_capture_create)

    svc = _svc(mock_db, diet_log_repo=diet_repo, food_item_repo=food_repo)
    body = DietLogCreate(
        food_item_id=10,
        serving_count=Decimal("1.23456"),
        meal_type=MealType.LUNCH,
        record_at=None,
    )
    await svc._prepare_log_data(1, body)

    rounded = Decimal("1.23")
    assert captured["serving_count"] == rounded
    expected = svc._calculate_nutrients(rounded, forked)
    assert captured["logged_calories"] == expected["logged_calories"]
    assert captured["logged_protein"] == expected["logged_protein"]
    unrounded = svc._calculate_nutrients(Decimal("1.23456"), forked)
    assert captured["logged_calories"] != unrounded["logged_calories"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_will_fork_prepare_commit_and_return_read(mock_db: AsyncMock) -> None:
    """create_log：_prepare_log_data（Fork＋建立紀錄）後 commit，回傳 DietLogRead。"""
    forked = _food_item(
        id=20,
        name="飯",
        brand="B",
        serving_unit="份",
        calories=100.0,
        protein=10.0,
        fat=5.0,
        carbohydrates=20.0,
        sodium=10.0,
    )
    created_log = _diet_log_row(id=1, food_item_id=20)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=_food_item(id=10, is_public=True, creator_id=999))
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(return_value=forked)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    diet_repo.create = AsyncMock(return_value=created_log)

    svc = _svc(mock_db, diet_log_repo=diet_repo, food_item_repo=food_repo)
    body = DietLogCreate(food_item_id=10, serving_count=Decimal("1.0"), meal_type=MealType.LUNCH, record_at=None)
    out = await svc.create_log(1, body)

    mock_db.commit.assert_awaited_once()
    assert out.id == 1
    assert out.logged_calories == 100.0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_logs_batch_will_commit_once(mock_db: AsyncMock) -> None:
    """create_logs_batch：多筆 _prepare_log_data 後只 commit 一次。"""
    forked = _food_item(id=20)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=_food_item(id=10, is_public=True, creator_id=999))
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(return_value=forked)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    diet_repo.create = AsyncMock(side_effect=[_diet_log_row(id=1), _diet_log_row(id=2)])

    svc = _svc(mock_db, diet_log_repo=diet_repo, food_item_repo=food_repo)
    items = [
        DietLogCreate(food_item_id=10, serving_count=Decimal("1.0"), meal_type=MealType.BREAKFAST, record_at=None),
        DietLogCreate(food_item_id=10, serving_count=Decimal("2.0"), meal_type=MealType.DINNER, record_at=None),
    ]
    out = await svc.create_logs_batch(1, items)

    assert len(out) == 2
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_prepare_log_data_given_existing_client_uuid_will_short_circuit_without_fork(
    mock_db: AsyncMock,
) -> None:
    """_prepare_log_data：重送相同 client_uuid 時直接回傳既有紀錄，不重跑 _fork_food。"""
    existing = _diet_log_row(id=7, food_item_id=20)
    food_repo = AsyncMock(spec=FoodItemRepository)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_user_and_client_uuid = AsyncMock(return_value=existing)

    svc = _svc(mock_db, diet_log_repo=diet_repo, food_item_repo=food_repo)
    body = DietLogCreate(food_item_id=10, serving_count=Decimal("1.0"), meal_type=MealType.LUNCH, record_at=None)
    result = await svc._prepare_log_data(1, body)

    assert result is existing
    food_repo.get_by_id_for_update.assert_not_awaited()
    diet_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_prepare_log_data_given_client_uuid_race_will_return_existing(mock_db: AsyncMock) -> None:
    """_prepare_log_data：INSERT 撞到 client_uuid 唯一約束（併發重送）時，回查到既有資源並回傳。"""

    def _raise_unique_violation(*_args: object, **_kwargs: object) -> None:
        raise DatabaseError() from IntegrityError("unique violation", {}, Exception())

    client_uuid = uuid4()
    forked = _food_item(id=20)
    existing = _diet_log_row(id=99, food_item_id=20)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=_food_item(id=10, is_public=True, creator_id=999))
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(return_value=forked)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, existing])
    diet_repo.create = AsyncMock(side_effect=_raise_unique_violation)

    svc = _svc(mock_db, diet_log_repo=diet_repo, food_item_repo=food_repo)
    body = DietLogCreate(
        food_item_id=10,
        serving_count=Decimal("1.0"),
        meal_type=MealType.LUNCH,
        record_at=None,
        client_uuid=client_uuid,
    )
    result = await svc._prepare_log_data(1, body)

    assert result is existing
    assert diet_repo.get_by_user_and_client_uuid.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_logs_given_repo_page_will_map_to_read(mock_db: AsyncMock) -> None:
    """search_logs：分頁結果轉成 PageData[DietLogRead]。"""
    row = _diet_log_row()
    page = PageData(items=[row], total=1, page=1, per_page=20, total_pages=1)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.search_logs = AsyncMock(return_value=page)

    svc = _svc(mock_db, diet_log_repo=diet_repo)
    params = DietLogSearchParams(page=1, per_page=20, start_date=None, end_date=None, meal_type=None)
    result = await svc.search_logs(1, params)

    assert result.total == 1
    assert result.items[0].id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_daily_summary_given_repo_page_will_map(mock_db: AsyncMock) -> None:
    """get_daily_summary：將 Repository 日彙總分頁轉成 PageData[DailySummary]。"""
    row = _daily_summary_row()
    page = PageData(items=[row], total=1, page=1, per_page=20, total_pages=1)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_daily_summaries_paginated = AsyncMock(return_value=page)

    svc = _svc(mock_db, diet_log_repo=diet_repo)
    params = DietLogSummaryParams.model_validate(
        {
            "start_date": date(2026, 4, 1),
            "end_date": date(2026, 4, 7),
            "page": 1,
            "per_page": 20,
        }
    )
    result = await svc.get_daily_summary(1, params)

    assert result.items[0].total_calories == 500.0
    assert isinstance(result.items[0], DailySummary)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_explicit_null_serving_count_will_not_zero_serving(mock_db: AsyncMock) -> None:
    """update_log：PATCH explicit null 的 serving_count 視同 omit，不將份數清零（M-17）。"""
    log = _diet_log_row(serving_count=1.0, logged_calories=100.0)
    updated = _diet_log_row(serving_count=1.0, logged_calories=100.0)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    diet_repo.update = AsyncMock(return_value=updated)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    await svc.update_log(1, user, DietLogUpdate.model_validate({"serving_count": None}))

    update_payload = diet_repo.update.await_args.args[1]
    assert "serving_count" not in update_payload
    assert update_payload.get("logged_calories") is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_log：紀錄不存在時拋 NotFoundError。"""
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(NotFoundError, match="找不到該飲食紀錄"):
        await svc.update_log(99, user, DietLogUpdate.model_validate({"serving_count": 2.0}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_other_user_non_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """update_log：非擁有者且非管理員不可修改。"""
    log = _diet_log_row(user_id=2)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(AccessDeniedError, match="無權修改"):
        await svc.update_log(1, user, DietLogUpdate.model_validate({"serving_count": 2.0}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_serving_change_with_food_id_will_recalculate(mock_db: AsyncMock) -> None:
    """update_log：變更份數且仍有 food_item_id 時，依食物重算營養素。"""
    log = _diet_log_row(serving_count=1.0, food_item_id=5, logged_calories=100.0)
    food = _food_item(id=5, calories=100.0, protein=10.0, fat=5.0, carbohydrates=20.0, sodium=0.0)
    updated = _diet_log_row(serving_count=2.0, logged_calories=200.0, logged_protein=20.0)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    diet_repo.update = AsyncMock(return_value=updated)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id = AsyncMock(return_value=food)

    svc = _svc(mock_db, diet_log_repo=diet_repo, food_item_repo=food_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    out = await svc.update_log(1, user, DietLogUpdate.model_validate({"serving_count": 2.0}))

    mock_db.commit.assert_awaited_once()
    assert out.serving_count == 2.0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_serving_change_without_food_id_will_scale_snapshot(mock_db: AsyncMock) -> None:
    """update_log：food_item_id 為空時，依份數比例縮放既有快照營養素。"""
    log = _diet_log_row(
        serving_count=1.0,
        food_item_id=None,
        logged_calories=100.0,
        logged_protein=10.0,
        logged_fat=5.0,
        logged_carbs=20.0,
        logged_sodium=30.0,
    )
    updated = _diet_log_row(
        serving_count=2.0,
        food_item_id=None,
        logged_calories=200.0,
        logged_protein=20.0,
        logged_fat=10.0,
        logged_carbs=40.0,
        logged_sodium=60.0,
    )
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    diet_repo.update = AsyncMock(return_value=updated)

    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    out = await svc.update_log(1, user, DietLogUpdate.model_validate({"serving_count": 2.0}))

    call_update = diet_repo.update.await_args[0][1]
    assert call_update["logged_calories"] == 200.0
    assert out.logged_calories == 200.0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_detached_snapshot_overflow_will_not_write_or_commit(mock_db: AsyncMock) -> None:
    """update_log：無 FoodItem 的 Snapshot 比例放大超界時不得寫入或 commit。"""
    log = _diet_log_row(
        serving_count=1,
        food_item_id=None,
        logged_calories=Decimal("999999999.9"),
        logged_protein=0,
        logged_fat=0,
        logged_carbs=0,
        logged_sodium=0,
    )
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(BusinessError, match="超出可儲存範圍"):
        await svc.update_log(1, user, DietLogUpdate.model_validate({"serving_count": 2}))

    diet_repo.update.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_other_user_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """普通 Diet API 不允許 Admin 修改他人紀錄。"""
    log = _diet_log_row(user_id=2, serving_count=1.0, food_item_id=None)
    updated = _diet_log_row(user_id=2, serving_count=1.5, food_item_id=None)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    diet_repo.update = AsyncMock(return_value=updated)

    svc = _svc(mock_db, diet_log_repo=diet_repo)
    admin = TokenUser(user_id=9, user_uuid="u", jti="test-jti", role_name=RoleName.ADMIN, active_modules=[])

    with pytest.raises(AccessDeniedError, match="無權修改"):
        await svc.update_log(1, admin, DietLogUpdate.model_validate({"serving_count": 1.5}))

    diet_repo.update.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_repo_returns_none_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_log：更新目標在競態中消失時不得 commit。"""
    log = _diet_log_row(user_id=1, serving_count=1, food_item_id=None)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    diet_repo.update = AsyncMock(return_value=None)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(NotFoundError, match="找不到該飲食紀錄"):
        await svc.update_log(1, user, DietLogUpdate.model_validate({"serving_count": 2}))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_log：紀錄不存在時拋 NotFoundError。"""
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(NotFoundError, match="找不到該飲食紀錄"):
        await svc.delete_log(99, user)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_other_user_non_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """delete_log：非擁有者且非管理員不可刪除。"""
    log = _diet_log_row(user_id=2)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_log(1, user)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_owner_will_delete_and_commit(mock_db: AsyncMock) -> None:
    """delete_log：擁有者可刪除並 commit。"""
    log = _diet_log_row(user_id=1)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    diet_repo.soft_delete = AsyncMock(return_value=True)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    ok = await svc.delete_log(1, user)

    assert ok is True
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_repo_returns_false_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_log：刪除目標在競態中消失時不得 commit。"""
    log = _diet_log_row(user_id=1)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    diet_repo.soft_delete = AsyncMock(return_value=False)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    user = TokenUser(user_id=1, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])

    with pytest.raises(NotFoundError, match="找不到該飲食紀錄"):
        await svc.delete_log(1, user)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_log_given_other_user_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """普通 Diet API 不允許 Admin 刪除他人紀錄。"""
    log = _diet_log_row(user_id=2)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_by_id = AsyncMock(return_value=log)
    diet_repo.soft_delete = AsyncMock(return_value=True)
    svc = _svc(mock_db, diet_log_repo=diet_repo)
    admin = TokenUser(user_id=9, user_uuid="u", jti="test-jti", role_name=RoleName.ADMIN, active_modules=[])

    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_log(1, admin)

    diet_repo.soft_delete.assert_not_called()
    mock_db.commit.assert_not_called()
