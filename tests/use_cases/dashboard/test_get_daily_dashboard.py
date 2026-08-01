# tests/use_cases/dashboard/test_get_daily_dashboard.py
"""GetDailyDashboardUseCase 單元測試（Repository 以 AsyncMock，驗證彙總與 TDEE 邏輯）。"""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.features.health.repositories import BodyMetricLogRepository
from app.features.nutrition.repositories import DietLogRepository
from app.features.user.repositories import UserRepository
from app.shared.constants import MealType
from app.use_cases.dashboard.get_daily_dashboard import GetDailyDashboardUseCase


def _diet_log_raw(
    *,
    id: int = 1,
    meal_type: MealType = MealType.LUNCH,
    logged_calories: float = 500.0,
    logged_protein: float = 25.0,
    logged_fat: float = 10.0,
    logged_carbs: float = 50.0,
) -> SimpleNamespace:
    """模擬 ORM 列，可經 DietLogRead.model_validate 轉換。"""
    return SimpleNamespace(
        id=id,
        food_item_id=1,
        record_at=datetime(2026, 4, 7, 12, 0, 0, tzinfo=UTC),
        meal_type=meal_type,
        serving_count=1.0,
        snapshot_food_name="飯",
        snapshot_brand=None,
        snapshot_unit="份",
        logged_calories=logged_calories,
        logged_protein=logged_protein,
        logged_fat=logged_fat,
        logged_carbs=logged_carbs,
        logged_sodium=100.0,
        client_uuid=uuid4(),
        updated_at=datetime(2026, 4, 7, 12, 0, 0, tzinfo=UTC),
    )


def _use_case(
    *,
    diet_repo: AsyncMock,
    body_repo: AsyncMock,
    user_repo: AsyncMock,
) -> GetDailyDashboardUseCase:
    return GetDailyDashboardUseCase(diet_repo, body_repo, user_repo)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_empty_logs_and_no_tdee_will_return_dashboard_without_comparison() -> None:
    """execute：無飲食紀錄、無身體指標 TDEE nutrition_target_comparison 為 None，熱量比例全零。"""
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_logs_by_date = AsyncMock(return_value=[])
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.get_latest_log = AsyncMock(return_value=None)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(return_value=SimpleNamespace(profile=None))

    uc = _use_case(diet_repo=diet_repo, body_repo=body_repo, user_repo=user_repo)
    d = date(2026, 4, 7)
    result = await uc.execute(user_id=1, target_date=d)

    assert result.target_date == d
    assert result.meal_groups == []
    assert result.nutrition_target_comparison is None
    assert result.macro_ratio.protein_ratio == 0
    assert result.macro_ratio.fat_ratio == 0
    assert result.macro_ratio.carbs_ratio == 0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_metric_without_tdee_will_skip_nutrition_target_comparison() -> None:
    """execute：有身體紀錄但 tdee 為空時不組 nutrition_target_comparison。"""
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_logs_by_date = AsyncMock(return_value=[])
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.get_latest_log = AsyncMock(return_value=SimpleNamespace(tdee=None, target_calories=None))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(return_value=SimpleNamespace(profile=None))

    uc = _use_case(diet_repo=diet_repo, body_repo=body_repo, user_repo=user_repo)
    result = await uc.execute(1, date(2026, 4, 1))

    assert result.nutrition_target_comparison is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_logs_and_tdee_will_build_meal_groups_macro_and_comparison() -> None:
    """execute：有紀錄與 TDEE 時組餐別分組、熱量比例與 TDEE 對比（無 profile 用預設 20/30/50）。"""
    logs = [
        _diet_log_raw(
            id=1,
            meal_type=MealType.BREAKFAST,
            logged_calories=300,
            logged_protein=20,
            logged_fat=10,
            logged_carbs=30,
        ),
        _diet_log_raw(
            id=2,
            meal_type=MealType.BREAKFAST,
            logged_calories=200,
            logged_protein=10,
            logged_fat=5,
            logged_carbs=20,
        ),
        _diet_log_raw(
            id=3,
            meal_type=MealType.LUNCH,
            logged_calories=400,
            logged_protein=30,
            logged_fat=15,
            logged_carbs=40,
        ),
    ]
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_logs_by_date = AsyncMock(return_value=logs)
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.get_latest_log = AsyncMock(return_value=SimpleNamespace(tdee=2000.0, target_calories=None))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(return_value=SimpleNamespace(profile=None))

    uc = _use_case(diet_repo=diet_repo, body_repo=body_repo, user_repo=user_repo)
    result = await uc.execute(1, date(2026, 4, 7))

    assert len(result.meal_groups) == 2
    by_meal = {g.meal_type: g for g in result.meal_groups}
    assert by_meal[MealType.BREAKFAST].total_calories == 500.0
    assert by_meal[MealType.LUNCH].total_calories == 400.0

    assert result.nutrition_target_comparison is not None
    assert result.nutrition_target_comparison.calories.target == 2000.0
    assert result.nutrition_target_comparison.calories.consumed == 900.0

    # 預設蛋白 20% → 2000*0.2/4 = 100g 目標
    assert result.nutrition_target_comparison.protein.target == 100.0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_profile_ratios_will_use_for_tdee_targets() -> None:
    """execute：有 UserProfile 時以 profile 的碳水／蛋白／脂肪比例計算目標克數。"""
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_logs_by_date = AsyncMock(return_value=[_diet_log_raw()])
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.get_latest_log = AsyncMock(return_value=SimpleNamespace(tdee=2000.0, target_calories=None))
    profile = SimpleNamespace(protein_ratio=30, fat_ratio=25, carbs_ratio=45)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(return_value=SimpleNamespace(profile=profile))

    uc = _use_case(diet_repo=diet_repo, body_repo=body_repo, user_repo=user_repo)
    result = await uc.execute(1, date(2026, 4, 7))

    assert result.nutrition_target_comparison is not None
    # 蛋白 30%：2000*0.3/4 = 150g
    assert result.nutrition_target_comparison.protein.target == Decimal("150")
    # 脂肪 25%：decimal_round((2000*0.25/9), 2) 與 _build_macro_detail 一致
    assert result.nutrition_target_comparison.fat.target == Decimal("55.56")
    # 碳水 45%：2000*0.45/4 = 225g
    assert result.nutrition_target_comparison.carbs.target == Decimal("225")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_will_fetch_latest_metric_and_profile_back_to_back() -> None:
    """M-SP2-B04-03：latest_metric與profile必須緊鄰讀取（中間不夾運算），
    縮小兩者跨SELECT讀到不同時間點資料而拼出不一致nutrition_target_comparison的窗口。"""
    events: list[str] = []
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_logs_by_date = AsyncMock(return_value=[])

    async def _get_latest_log(*_args: object, **_kwargs: object) -> SimpleNamespace:
        events.append("metric")
        return SimpleNamespace(tdee=2000.0, target_calories=None)

    async def _get_profile(*_args: object, **_kwargs: object) -> SimpleNamespace:
        events.append("profile")
        return SimpleNamespace(profile=None)

    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.get_latest_log = AsyncMock(side_effect=_get_latest_log)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(side_effect=_get_profile)

    uc = _use_case(diet_repo=diet_repo, body_repo=body_repo, user_repo=user_repo)
    await uc.execute(1, date(2026, 4, 7))

    assert events == ["metric", "profile"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_calories_over_tdee_will_mark_excess() -> None:
    """execute：總熱量超過 TDEE 時熱量 MacroDetail.is_excess 為 True。"""
    high_cal = _diet_log_raw(logged_calories=2500.0, logged_protein=0, logged_fat=0, logged_carbs=0)
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_logs_by_date = AsyncMock(return_value=[high_cal])
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.get_latest_log = AsyncMock(return_value=SimpleNamespace(tdee=2000.0, target_calories=None))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(return_value=SimpleNamespace(profile=None))

    uc = _use_case(diet_repo=diet_repo, body_repo=body_repo, user_repo=user_repo)
    result = await uc.execute(1, date(2026, 4, 7))

    assert result.nutrition_target_comparison is not None
    assert result.nutrition_target_comparison.calories.is_excess is True
    assert result.nutrition_target_comparison.calories.remaining < 0
