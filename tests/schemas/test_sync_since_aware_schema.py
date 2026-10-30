"""各 feature 的 PWA sync 查詢參數：`since` 必須帶時區，naive 時間以 ValidationError 拒絕。"""

from datetime import UTC

import pytest
from pydantic import BaseModel, ValidationError

from app.features.finance.schemas.account_schema import AccountSyncParams
from app.features.finance.schemas.budget_schema import BudgetSyncParams
from app.features.finance.schemas.category_schema import CategorySyncParams
from app.features.finance.schemas.goal_schema import GoalSyncParams
from app.features.finance.schemas.transaction_schema import TransactionSyncParams
from app.features.fitness.schemas.exercise_schema import ExerciseSyncParams
from app.features.fitness.schemas.workout_schema import WorkoutSyncParams
from app.features.health.schemas.body_metric_schema import BodyMetricSyncParams
from app.features.life_calculator.schemas.life_calculator_person_schema import LifeCalculatorPersonSyncParams
from app.features.life_calculator.schemas.life_goal_schema import LifeGoalSyncParams
from app.features.nutrition.schemas.diet_log_schema import DietLogSyncParams
from app.features.nutrition.schemas.food_item_schema import FoodSyncParams

pytestmark = pytest.mark.unit

_SYNC_PARAMS: list[type[BaseModel]] = [
    AccountSyncParams,
    BudgetSyncParams,
    CategorySyncParams,
    GoalSyncParams,
    TransactionSyncParams,
    ExerciseSyncParams,
    WorkoutSyncParams,
    BodyMetricSyncParams,
    LifeCalculatorPersonSyncParams,
    LifeGoalSyncParams,
    DietLogSyncParams,
    FoodSyncParams,
]


@pytest.mark.parametrize("params_cls", _SYNC_PARAMS, ids=lambda cls: cls.__name__)
@pytest.mark.parametrize("naive_since", ["2026-01-01T00:00:00", "2026-01-01 08:30:00.123456"])
def test_sync_params_given_naive_since_will_raise_validation_error(
    params_cls: type[BaseModel], naive_since: str
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        params_cls(since=naive_since)

    assert [error["loc"] for error in exc_info.value.errors()] == [("since",)]


@pytest.mark.parametrize("params_cls", _SYNC_PARAMS, ids=lambda cls: cls.__name__)
@pytest.mark.parametrize("aware_since", ["2026-01-01T00:00:00Z", "2026-01-01T08:00:00+08:00"])
def test_sync_params_given_aware_since_will_accept_and_keep_timezone(
    params_cls: type[BaseModel], aware_since: str
) -> None:
    params = params_cls(since=aware_since)

    assert params.since.utcoffset() is not None  # type: ignore[attr-defined]
    assert params.since.astimezone(UTC).isoformat() == "2026-01-01T00:00:00+00:00"  # type: ignore[attr-defined]


@pytest.mark.parametrize("params_cls", _SYNC_PARAMS, ids=lambda cls: cls.__name__)
def test_sync_params_given_no_since_will_default_to_none(params_cls: type[BaseModel]) -> None:
    assert params_cls().since is None  # type: ignore[attr-defined]
