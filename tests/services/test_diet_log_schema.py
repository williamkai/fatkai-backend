"""DietLog schema 驗證單元測試（M-R3-12 批次上限）。"""

from datetime import datetime
from decimal import Decimal
from typing import TypedDict

import pytest
from pydantic import ValidationError

from app.features.nutrition.schemas.diet_log_schema import DietLogBatchCreate, DietLogCreate
from app.shared.constants import DIET_LOG_BATCH_MAX_ITEMS, MealType


class _DietLogItem(TypedDict):
    food_item_id: int
    serving_count: Decimal
    meal_type: MealType
    record_at: datetime | None


def _diet_log_item() -> _DietLogItem:
    return {
        "food_item_id": 1,
        "serving_count": Decimal("1.0"),
        "meal_type": MealType.LUNCH,
        "record_at": None,
    }


@pytest.mark.unit
def test_diet_log_batch_create_given_empty_items_will_raise_validation_error() -> None:
    """DietLogBatchCreate：空 items 應於 schema 層 422。"""
    with pytest.raises(ValidationError):
        DietLogBatchCreate(items=[])


@pytest.mark.unit
def test_diet_log_batch_create_given_over_max_items_will_raise_validation_error() -> None:
    """DietLogBatchCreate：超過上限筆數應於 schema 層 422。"""
    items = [DietLogCreate(**_diet_log_item()) for _ in range(DIET_LOG_BATCH_MAX_ITEMS + 1)]
    with pytest.raises(ValidationError):
        DietLogBatchCreate(items=items)


@pytest.mark.unit
def test_diet_log_batch_create_given_max_items_will_succeed() -> None:
    """DietLogBatchCreate：恰好上限筆數應通過驗證。"""
    items = [DietLogCreate(**_diet_log_item()) for _ in range(DIET_LOG_BATCH_MAX_ITEMS)]
    batch = DietLogBatchCreate(items=items)
    assert len(batch.items) == DIET_LOG_BATCH_MAX_ITEMS
