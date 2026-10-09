import pytest
from pydantic import ValidationError

from app.features.nutrition.schemas.food_item_schema import FoodCreate

_BASE: dict[str, object] = {
    "name": "測試食物",
    "serving_unit": "g",
    "calories": 100,
    "protein": 1,
    "fat": 1,
    "carbohydrates": 1,
}


@pytest.mark.unit
def test_vendor_ids_given_duplicates_will_dedupe_keeping_order() -> None:
    food = FoodCreate.model_validate({**_BASE, "vendor_ids": [2, 1, 2]})

    assert food.vendor_ids == [2, 1]


@pytest.mark.unit
@pytest.mark.parametrize("vendor_ids", [[0], [-1, 3]])
def test_vendor_ids_given_non_positive_id_will_raise_validation_error(vendor_ids: list[int]) -> None:
    with pytest.raises(ValidationError):
        FoodCreate.model_validate({**_BASE, "vendor_ids": vendor_ids})
