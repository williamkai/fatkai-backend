"""nutrition schema 小數位正規化（份數與營養素）。"""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.features.nutrition.schemas.diet_log_schema import DietLogCreate, DietLogUpdate
from app.features.nutrition.schemas.food_item_schema import FoodCreate, FoodUpdate
from app.shared.constants import MealType


@pytest.mark.unit
def test_diet_log_create_given_excess_serving_precision_will_round_to_two_places() -> None:
    parsed = DietLogCreate.model_validate(
        {"food_item_id": 1, "serving_count": "1.23456", "meal_type": MealType.LUNCH.value}
    )
    assert parsed.serving_count == Decimal("1.23")


@pytest.mark.unit
def test_diet_log_update_given_excess_serving_precision_will_round_to_two_places() -> None:
    parsed = DietLogUpdate.model_validate({"serving_count": "1.5515"})
    assert parsed.serving_count == Decimal("1.55")


@pytest.mark.unit
def test_diet_log_update_given_explicit_null_serving_count_will_strip_field() -> None:
    parsed = DietLogUpdate.model_validate({"serving_count": None})
    assert "serving_count" not in parsed.model_fields_set


@pytest.mark.unit
def test_food_create_given_excess_precision_will_normalize_serving_and_nutrients() -> None:
    parsed = FoodCreate.model_validate(
        {
            "name": "測試食物",
            "serving_amount": "100.0005",
            "calories": "10.05",
            "protein": "1.005",
            "fat": "0",
            "carbohydrates": "0",
        }
    )
    assert parsed.serving_amount == Decimal("100.00")
    assert parsed.calories == Decimal("10.1")
    assert parsed.protein == Decimal("1.01")


@pytest.mark.unit
def test_food_update_given_excess_sodium_precision_will_round_to_integer() -> None:
    parsed = FoodUpdate.model_validate({"sodium": "75.6"})
    assert parsed.sodium == Decimal("76")


@pytest.mark.unit
def test_food_update_given_omitted_name_will_accept() -> None:
    parsed = FoodUpdate.model_validate({"sodium": "10"})
    assert "name" not in parsed.model_fields_set


@pytest.mark.parametrize("name", ["", "   "])
@pytest.mark.unit
def test_food_update_given_empty_name_will_raise_validation_error(name: str) -> None:
    with pytest.raises(ValidationError):
        FoodUpdate.model_validate({"name": name})
