"""各模組精度回歸測試（Phase 3）。"""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.fitness.repositories import ExerciseRepository, WorkoutSessionRepository, WorkoutSetRepository
from app.features.fitness.schemas.workout_schema import WorkoutSetDetail
from app.features.fitness.services.workout_service import WorkoutService
from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.services.body_metric_service import BodyMetricService
from app.features.nutrition.repositories import DietLogRepository, FoodItemRepository
from app.features.nutrition.services import DietLogService
from app.models import FoodItem
from app.shared.numeric import decimal_round, to_decimal


@pytest.mark.unit
def test_diet_calculate_nutrients_given_one_and_half_serving_will_round_per_field() -> None:
    """nutrition：1.5 份時 logged_* 依欄位語意 round。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = DietLogService(mock_db, AsyncMock(spec=DietLogRepository), AsyncMock(spec=FoodItemRepository))
    food = cast(
        FoodItem,
        SimpleNamespace(
            calories=Decimal("33.3"),
            protein=Decimal("10.11"),
            fat=Decimal("5.555"),
            carbohydrates=Decimal("20.004"),
            sodium=Decimal("50.4"),
        ),
    )
    out = svc._calculate_nutrients(Decimal("1.5"), food)
    assert out["logged_calories"] == Decimal("50.0")
    assert out["logged_protein"] == Decimal("15.17")
    assert out["logged_sodium"] == Decimal("76")


@pytest.mark.unit
def test_workout_normalize_set_data_given_fractional_input_will_align_db_precision() -> None:
    """fitness：寫入前 weight 2 位、RPE 1 位小數。"""
    svc = WorkoutService(
        AsyncMock(spec=AsyncSession),
        AsyncMock(spec=WorkoutSessionRepository),
        AsyncMock(spec=WorkoutSetRepository),
        AsyncMock(spec=ExerciseRepository),
    )
    data: dict = {"weight": 22.5, "rpe": 8.55}
    svc._normalize_set_data(data)
    assert data["weight"] == Decimal("22.50")
    assert data["rpe"] == Decimal("8.6")


@pytest.mark.unit
def test_workout_display_text_given_22_5kg_will_not_show_float_artifact() -> None:
    """fitness：22.5 kg 不應顯示 22.499999...。"""
    detail = WorkoutSetDetail(
        set_id=100,
        session_id=10,
        session_start_time=datetime(2026, 1, 1, 8, tzinfo=UTC),
        set_order=1,
        weight=Decimal("22.50"),
        reps=8,
        rpe=Decimal("8.5"),
    )

    assert detail.display_text == "22.5kg x 8 @RPE 8.5"


@pytest.mark.unit
def test_body_metric_normalize_given_70_55kg_will_store_two_decimals() -> None:
    """health：體重 70.55 kg 寫入前正規化。"""
    svc = BodyMetricService(AsyncMock(spec=AsyncSession), AsyncMock(spec=BodyMetricLogRepository))
    data: dict = {"weight": 70.55, "height": 175.006, "body_fat": 15.556}
    svc._normalize_metric_fields(data)
    assert data["weight"] == Decimal("70.55")
    assert data["height"] == Decimal("175.01")
    assert data["body_fat"] == Decimal("15.56")


@pytest.mark.unit
def test_finance_decimal_sum_given_many_small_amounts_will_not_drift() -> None:
    """finance：大量小額加總全程 Decimal。"""
    amounts = [Decimal("0.01")] * 100
    total = sum(amounts, Decimal("0"))
    assert decimal_round(total, 2) == Decimal("1.00")
    assert to_decimal(total) == Decimal("1.00")
