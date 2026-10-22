from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.features.nutrition.schemas.food_recommendation_schema import FoodRecommendationRequest
from app.shared.constants import Allergen

_SLOT: dict[str, object] = {}
_TEMPLATE: dict[str, object] = {"slots": [_SLOT]}
_BASE: dict[str, object] = {"templates": [_TEMPLATE]}


def _with(**overrides: object) -> dict[str, object]:
    return {**_BASE, **overrides}


@pytest.mark.unit
def test_request_given_minimal_body_will_apply_defaults() -> None:
    request = FoodRecommendationRequest.model_validate(_BASE)

    assert request.bundle_count == 5
    assert request.pool_size == 20
    assert request.seed is None
    assert request.nutrient_ranges.calories is None
    assert request.templates[0].slots[0].category_ids == []


@pytest.mark.unit
def test_request_given_only_min_or_only_max_will_accept() -> None:
    request = FoodRecommendationRequest.model_validate(
        _with(nutrient_ranges={"protein": {"min": 45}, "fat": {"max": 20}})
    )

    assert request.nutrient_ranges.protein is not None
    assert request.nutrient_ranges.protein.min == Decimal("45")
    assert request.nutrient_ranges.protein.max is None
    assert request.nutrient_ranges.fat is not None
    assert request.nutrient_ranges.fat.max == Decimal("20")


@pytest.mark.unit
def test_request_given_min_equal_max_will_accept() -> None:
    request = FoodRecommendationRequest.model_validate(_with(nutrient_ranges={"calories": {"min": 500, "max": 500}}))

    assert request.nutrient_ranges.calories is not None


@pytest.mark.unit
@pytest.mark.parametrize("nutrient", ["calories", "protein", "fat", "carbohydrates"])
def test_request_given_min_greater_than_max_will_raise(nutrient: str) -> None:
    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate(_with(nutrient_ranges={nutrient: {"min": 10, "max": 5}}))


@pytest.mark.unit
def test_request_given_negative_bound_will_raise() -> None:
    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate(_with(nutrient_ranges={"fat": {"min": -1}}))


@pytest.mark.unit
def test_request_given_extra_decimal_places_will_round() -> None:
    request = FoodRecommendationRequest.model_validate(_with(nutrient_ranges={"protein": {"min": "10.005"}}))

    assert request.nutrient_ranges.protein is not None
    assert request.nutrient_ranges.protein.min == Decimal("10.01")


@pytest.mark.unit
@pytest.mark.parametrize("templates", [[], [_TEMPLATE] * 4])
def test_request_given_template_count_out_of_bounds_will_raise(templates: list[object]) -> None:
    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate({"templates": templates})


@pytest.mark.unit
def test_request_given_three_templates_with_three_slots_will_accept() -> None:
    template = {"slots": [_SLOT] * 3}

    request = FoodRecommendationRequest.model_validate({"templates": [template] * 3})

    assert len(request.templates) == 3


@pytest.mark.unit
@pytest.mark.parametrize("slots", [[], [_SLOT] * 4])
def test_request_given_slot_count_out_of_bounds_will_raise(slots: list[object]) -> None:
    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate({"templates": [{"slots": slots}]})


@pytest.mark.unit
def test_request_given_slot_category_ids_over_limit_will_raise() -> None:
    slot = {"category_ids": list(range(1, 12))}

    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate({"templates": [{"slots": [slot]}]})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "values"),
    [
        ("category_ids", list(range(1, 12))),
        ("exclude_category_ids", list(range(1, 12))),
        ("vendor_ids", list(range(1, 12))),
        ("exclude_vendor_ids", list(range(1, 12))),
        ("channels", ["convenience_store"] * 11),
        ("exclude_channels", ["convenience_store"] * 11),
    ],
)
def test_request_given_filter_list_over_limit_will_raise(field: str, values: list[object]) -> None:
    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate(_with(filters={field: values}))


@pytest.mark.unit
def test_request_given_filter_lists_at_limit_will_accept() -> None:
    request = FoodRecommendationRequest.model_validate(
        _with(filters={"category_ids": list(range(1, 11)), "exclude_allergens": ["milk", "egg"]})
    )

    assert len(request.filters.category_ids) == 10


@pytest.mark.unit
def test_request_given_duplicate_filter_values_will_dedupe_keeping_order() -> None:
    request = FoodRecommendationRequest.model_validate(
        _with(filters={"vendor_ids": [2, 1, 2], "exclude_allergens": ["egg", "milk", "egg"]})
    )

    assert request.filters.vendor_ids == [2, 1]
    assert [a.value for a in request.filters.exclude_allergens] == ["egg", "milk"]


@pytest.mark.unit
def test_request_given_non_positive_id_will_raise() -> None:
    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate(_with(filters={"vendor_ids": [0]}))


@pytest.mark.unit
@pytest.mark.parametrize(
    "field, value", [("bundle_count", 0), ("bundle_count", 11), ("pool_size", 0), ("pool_size", 51)]
)
def test_request_given_count_out_of_bounds_will_raise(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate(_with(**{field: value}))


@pytest.mark.unit
def test_request_given_count_at_maximum_will_accept() -> None:
    request = FoodRecommendationRequest.model_validate(_with(bundle_count=10, pool_size=50))

    assert (request.bundle_count, request.pool_size) == (10, 50)


@pytest.mark.unit
def test_request_given_negative_seed_will_raise() -> None:
    with pytest.raises(ValidationError):
        FoodRecommendationRequest.model_validate(_with(seed=-1))


@pytest.mark.unit
def test_request_given_all_allergens_will_accept() -> None:
    request = FoodRecommendationRequest.model_validate(
        _with(filters={"exclude_allergens": [a.value for a in Allergen]})
    )

    assert set(request.filters.exclude_allergens) == set(Allergen)
