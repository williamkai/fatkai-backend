import pytest
from pydantic import BaseModel, ValidationError

from app.features.nutrition.schemas.diet_log_schema import DietLogUpdate
from app.features.nutrition.schemas.food_item_schema import FoodUpdate


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "field_name"),
    [
        (FoodUpdate, "name"),
        (FoodUpdate, "serving_amount"),
        (FoodUpdate, "serving_unit"),
        (FoodUpdate, "total_servings"),
        (FoodUpdate, "calories"),
        (FoodUpdate, "protein"),
        (FoodUpdate, "fat"),
        (FoodUpdate, "carbohydrates"),
        (DietLogUpdate, "meal_type"),
        (DietLogUpdate, "record_at"),
    ],
)
def test_patch_schema_given_required_field_is_explicit_null_will_reject(
    schema: type[BaseModel],
    field_name: str,
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate({field_name: None})


@pytest.mark.unit
@pytest.mark.parametrize(
    "field_name",
    ["brand", "description", "sodium", "sugar", "fiber", "saturated_fat", "trans_fat"],
)
def test_food_patch_schema_given_nullable_field_is_null_will_preserve_clear(field_name: str) -> None:
    parsed = FoodUpdate.model_validate({field_name: None})

    assert field_name in parsed.model_fields_set
    assert getattr(parsed, field_name) is None


@pytest.mark.unit
@pytest.mark.parametrize("schema", [FoodUpdate, DietLogUpdate])
def test_patch_schema_given_required_fields_are_omitted_will_allow_partial_update(
    schema: type[BaseModel],
) -> None:
    parsed = schema.model_validate({})

    assert parsed.model_fields_set == set()
