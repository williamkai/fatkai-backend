# tests/services/test_food_item_schema.py
"""M-SP2-B04-02：FoodCreate／FoodUpdate.description 需有長度上限。"""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.features.nutrition.constants import FOOD_DESCRIPTION_MAX_LENGTH
from app.features.nutrition.schemas.food_item_schema import FoodCreate, FoodUpdate


def _base_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "name": "蛋",
        "brand": "品牌",
        "serving_amount": Decimal("1"),
        "serving_unit": "份",
        "total_servings": Decimal("1"),
        "calories": Decimal("1"),
        "protein": Decimal("1"),
        "fat": Decimal("1"),
        "carbohydrates": Decimal("1"),
    }
    data.update(overrides)
    return data


@pytest.mark.unit
def test_food_create_given_description_over_limit_will_raise() -> None:
    with pytest.raises(ValidationError, match="description"):
        FoodCreate.model_validate(_base_payload(description="A" * (FOOD_DESCRIPTION_MAX_LENGTH + 1)))


@pytest.mark.unit
def test_food_create_given_description_at_limit_will_pass() -> None:
    parsed = FoodCreate.model_validate(_base_payload(description="A" * FOOD_DESCRIPTION_MAX_LENGTH))
    assert parsed.description is not None
    assert len(parsed.description) == FOOD_DESCRIPTION_MAX_LENGTH


@pytest.mark.unit
def test_food_update_given_description_over_limit_will_raise() -> None:
    with pytest.raises(ValidationError, match="description"):
        FoodUpdate.model_validate({"description": "A" * (FOOD_DESCRIPTION_MAX_LENGTH + 1)})
