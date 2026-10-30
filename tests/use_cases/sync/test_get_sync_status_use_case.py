# tests/use_cases/sync/test_get_sync_status_use_case.py
"""GetSyncStatusUseCase 單元測試（Repository 以 AsyncMock，驗證 active_modules 過濾與空值語意）。"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from app.features.finance.repositories import FinanceSyncStatusRepo
from app.features.fitness.repositories import ExerciseRepository, WorkoutSessionRepository
from app.features.health.repositories import BodyMetricLogRepository
from app.features.nutrition.repositories import DietLogRepository, FoodItemRepository
from app.shared.constants import ModuleCode
from app.use_cases.sync.get_sync_status_use_case import GetSyncStatusUseCase


def _use_case() -> GetSyncStatusUseCase:
    """所有 repo 皆回傳 None（尚無資料），供只關心 active_modules 過濾行為的測試使用。"""
    body_metric_repo = AsyncMock(spec=BodyMetricLogRepository)
    food_item_repo = AsyncMock(spec=FoodItemRepository)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    diet_log_repo = AsyncMock(spec=DietLogRepository)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    finance_sync_status_repo = AsyncMock(spec=FinanceSyncStatusRepo)

    for repo in (
        body_metric_repo,
        food_item_repo,
        exercise_repo,
        diet_log_repo,
        workout_session_repo,
        finance_sync_status_repo,
    ):
        repo.get_latest_updated_at = AsyncMock(return_value=None)
    finance_sync_status_repo.get_latest_updated_at_breakdown = AsyncMock(
        return_value={"account": None, "category": None, "budget": None, "goal": None, "transaction": None}
    )

    return GetSyncStatusUseCase(
        body_metric_repo=body_metric_repo,
        food_item_repo=food_item_repo,
        exercise_repo=exercise_repo,
        diet_log_repo=diet_log_repo,
        workout_session_repo=workout_session_repo,
        finance_sync_status_repo=finance_sync_status_repo,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_module_not_active_will_be_excluded_from_response() -> None:
    """execute：使用者未開通的模組不會出現在回應中。"""
    uc = _use_case()

    result = await uc.execute(user_id=1, active_modules=[ModuleCode.BODY_METRIC.value], is_admin=False)

    assert [item.module for item in result.modules] == [ModuleCode.BODY_METRIC]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_active_module_with_no_data_will_return_none_latest_updated_at() -> None:
    """execute：有開通但尚無資料的模組，latest_updated_at 為 None，仍應出現在回應中。"""
    uc = _use_case()

    result = await uc.execute(user_id=1, active_modules=[ModuleCode.DIET_LOG.value], is_admin=False)

    assert len(result.modules) == 1
    assert result.modules[0].module == ModuleCode.DIET_LOG
    assert result.modules[0].latest_updated_at is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_finance_active_will_include_finance() -> None:
    """execute：FINANCE 底下 Account 已接上 PWA 增量同步，使用者開通時應出現在回應中。"""
    uc = _use_case()

    result = await uc.execute(
        user_id=1,
        active_modules=[ModuleCode.FINANCE.value, ModuleCode.WORKOUT_LOG.value],
        is_admin=False,
    )

    assert {item.module for item in result.modules} == {ModuleCode.FINANCE, ModuleCode.WORKOUT_LOG}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_all_modules_active_will_return_each_repos_latest_updated_at() -> None:
    """execute：全部模組皆開通時，逐一回傳各自 repo 查到的最新 updated_at。"""
    expected = datetime(2026, 7, 30, 12, 0, 0, tzinfo=UTC)
    body_metric_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_metric_repo.get_latest_updated_at = AsyncMock(return_value=expected)
    food_item_repo = AsyncMock(spec=FoodItemRepository)
    food_item_repo.get_latest_updated_at = AsyncMock(return_value=None)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_latest_updated_at = AsyncMock(return_value=None)
    diet_log_repo = AsyncMock(spec=DietLogRepository)
    diet_log_repo.get_latest_updated_at = AsyncMock(return_value=None)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_latest_updated_at = AsyncMock(return_value=None)
    finance_sync_status_repo = AsyncMock(spec=FinanceSyncStatusRepo)
    finance_sync_status_repo.get_latest_updated_at_breakdown = AsyncMock(
        return_value={"account": None, "category": None, "budget": None, "goal": None, "transaction": None}
    )

    uc = GetSyncStatusUseCase(
        body_metric_repo=body_metric_repo,
        food_item_repo=food_item_repo,
        exercise_repo=exercise_repo,
        diet_log_repo=diet_log_repo,
        workout_session_repo=workout_session_repo,
        finance_sync_status_repo=finance_sync_status_repo,
    )

    result = await uc.execute(
        user_id=1,
        active_modules=[
            ModuleCode.BODY_METRIC.value,
            ModuleCode.FOOD_LIB.value,
            ModuleCode.EXERCISE_LIB.value,
            ModuleCode.DIET_LOG.value,
            ModuleCode.WORKOUT_LOG.value,
            ModuleCode.FINANCE.value,
        ],
        is_admin=False,
    )

    by_module = {item.module: item.latest_updated_at for item in result.modules}
    assert by_module[ModuleCode.BODY_METRIC] == expected
    assert by_module[ModuleCode.FOOD_LIB] is None
    assert by_module[ModuleCode.FINANCE] is None
    assert len(result.modules) == 6
    body_metric_repo.get_latest_updated_at.assert_awaited_once_with(user_id=1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_finance_active_will_populate_sub_items_per_table() -> None:
    """FINANCE 底下 5 張獨立資料表要各自出現在 sub_items，供前端逐表比對游標；latest_updated_at
    則維持是這 5 個值的 max（衍生自同一份 breakdown，不會各查一次資料庫）。其餘模組不受影響，
    sub_items 固定是 None。"""
    account_at = datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)
    transaction_at = datetime(2026, 8, 1, 12, 0, 0, tzinfo=UTC)
    uc = _use_case()
    finance_repo = uc.finance_sync_status_repo
    finance_repo.get_latest_updated_at_breakdown = AsyncMock(
        return_value={
            "account": account_at,
            "category": None,
            "budget": None,
            "goal": None,
            "transaction": transaction_at,
        }
    )
    body_metric_repo = uc.body_metric_repo
    body_metric_repo.get_latest_updated_at = AsyncMock(return_value=None)

    result = await uc.execute(
        user_id=1,
        active_modules=[ModuleCode.FINANCE.value, ModuleCode.BODY_METRIC.value],
        is_admin=False,
    )

    by_module = {item.module: item for item in result.modules}
    finance_item = by_module[ModuleCode.FINANCE]
    assert finance_item.latest_updated_at == transaction_at
    assert finance_item.sub_items is not None
    assert {sub.key: sub.latest_updated_at for sub in finance_item.sub_items} == {
        "account": account_at,
        "category": None,
        "budget": None,
        "goal": None,
        "transaction": transaction_at,
    }
    assert by_module[ModuleCode.BODY_METRIC].sub_items is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_admin_with_empty_grants_will_return_all_supported_modules() -> None:
    uc = _use_case()

    result = await uc.execute(user_id=1, active_modules=[], is_admin=True)

    assert {item.module for item in result.modules} == {
        ModuleCode.BODY_METRIC,
        ModuleCode.FOOD_LIB,
        ModuleCode.EXERCISE_LIB,
        ModuleCode.DIET_LOG,
        ModuleCode.WORKOUT_LOG,
        ModuleCode.FINANCE,
    }
    finance = next(item for item in result.modules if item.module == ModuleCode.FINANCE)
    assert finance.sub_items is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_regular_user_without_grants_will_return_empty_modules() -> None:
    uc = _use_case()

    result = await uc.execute(user_id=1, active_modules=[], is_admin=False)

    assert result.modules == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_regular_user_subset_will_only_return_granted_modules() -> None:
    uc = _use_case()

    result = await uc.execute(
        user_id=1,
        active_modules=[ModuleCode.FOOD_LIB.value, ModuleCode.NOTE.value],
        is_admin=False,
    )

    assert [item.module for item in result.modules] == [ModuleCode.FOOD_LIB]
