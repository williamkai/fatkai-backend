"""food_recommendation 偏好命名空間契約：上限對齊推薦端點、單位明確、null 與未知欄位 422。"""

from typing import Any

import pytest
from pydantic import ValidationError

from app.features.user.schemas.user_preferences_schema import UserPreferences
from app.features.user.schemas.user_schema import UserProfileUpdate
from app.shared.constants import Allergen, VendorChannel

_LIST_MAX_COUNT = 10  # 對齊推薦端點 RECOMMEND_MAX_FILTER_ITEMS
_TARGET_CALORIES = {"mode": "target", "lower_tolerance_pct": 20, "upper_tolerance_pct": 20}
_TARGET_PROTEIN = {"mode": "target", "lower_tolerance_g": 5, "upper_tolerance_g": 20}


def _patch(food_recommendation: dict[str, Any]) -> dict[str, Any]:
    return {"preferences": {"food_recommendation": food_recommendation}}


@pytest.mark.unit
def test_patch_given_full_food_recommendation_will_keep_only_set_fields() -> None:
    body = UserProfileUpdate.model_validate(
        _patch(
            {
                "calories": _TARGET_CALORIES,
                "protein": _TARGET_PROTEIN,
                "fat": {"mode": "max_only", "upper_tolerance_g": 3},
                "carbohydrates": {"mode": "unlimited"},
                "exclude_allergens": ["milk", "egg"],
                "exclude_category_ids": [1, 2],
                "vendor_ids": [3],
                "channels": ["convenience_store"],
            }
        )
    )

    dumped = body.model_dump(exclude_unset=True, mode="json")["preferences"]["food_recommendation"]
    assert dumped["calories"] == {"mode": "target", "lower_tolerance_pct": 20.0, "upper_tolerance_pct": 20.0}
    assert dumped["carbohydrates"]["mode"] == "unlimited"
    assert dumped["exclude_allergens"] == ["milk", "egg"]


@pytest.mark.unit
def test_patch_given_omitted_leaf_will_not_appear_in_dump() -> None:
    body = UserProfileUpdate.model_validate(_patch({"vendor_ids": [1]}))

    assert body.model_dump(exclude_unset=True) == {"preferences": {"food_recommendation": {"vendor_ids": [1]}}}


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"food_recommendation": None},
        {"food_recommendation": {"calories": None}},
        {"food_recommendation": {"exclude_allergens": None}},
        {"food_recommendation": {"vendor_ids": None}},
        {"food_recommendation": {"unknown_leaf": []}},
        {"food_recommendation": {"calories": {"mode": "unlimited", "unknown": 1}}},
        {"food_recommendation": {"min": 1}},
        {"food_recommendation": {"calories": {"mode": "bogus"}}},
    ],
)
def test_patch_given_null_or_unknown_key_will_raise_validation_error(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate({"preferences": payload})


@pytest.mark.unit
@pytest.mark.parametrize(
    "leaf",
    [
        {"calories": {"mode": "target", "lower_tolerance_pct": 20}},
        {"calories": {"mode": "target", "upper_tolerance_pct": 20}},
        {"calories": {"mode": "target", "lower_tolerance_pct": 101, "upper_tolerance_pct": 20}},
        {"calories": {"mode": "target", "lower_tolerance_pct": -1, "upper_tolerance_pct": 20}},
        {"calories": {"mode": "target", "lower_tolerance_g": 5, "upper_tolerance_g": 5}},
        {"protein": {"mode": "target", "lower_tolerance_g": 5}},
        {"protein": {"mode": "target", "lower_tolerance_g": 5, "upper_tolerance_g": 501}},
        {"protein": {"mode": "target", "lower_tolerance_g": -1, "upper_tolerance_g": 5}},
        {"protein": {"mode": "max_only", "upper_tolerance_pct": 5}},
        {"fat": {"mode": "max_only", "upper_tolerance_g": 501}},
    ],
)
def test_patch_given_invalid_tolerance_will_raise_validation_error(leaf: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate(_patch(leaf))


@pytest.mark.unit
def test_patch_given_list_over_limit_will_raise_validation_error() -> None:
    over = _LIST_MAX_COUNT + 1
    for leaf in ("exclude_category_ids", "vendor_ids"):
        with pytest.raises(ValidationError):
            UserProfileUpdate.model_validate(_patch({leaf: list(range(1, over + 1))}))
    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate(_patch({"channels": list(VendorChannel) * 4}))


@pytest.mark.unit
def test_patch_given_all_allergens_will_pass_and_extra_will_fail() -> None:
    members = [a.value for a in Allergen]
    body = UserProfileUpdate.model_validate(_patch({"exclude_allergens": members}))
    assert (
        body.model_dump(exclude_unset=True, mode="json")["preferences"]["food_recommendation"]["exclude_allergens"]
        == members
    )

    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate(_patch({"exclude_allergens": [*members, "milk"]}))
    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate(_patch({"exclude_allergens": ["not_an_allergen"]}))


@pytest.mark.unit
def test_patch_given_duplicate_ids_will_dedupe_keeping_order() -> None:
    body = UserProfileUpdate.model_validate(_patch({"vendor_ids": [3, 1, 3, 2, 1]}))

    assert body.model_dump(exclude_unset=True)["preferences"]["food_recommendation"]["vendor_ids"] == [3, 1, 2]


@pytest.mark.unit
def test_preferences_given_no_food_recommendation_will_default_to_none() -> None:
    assert UserPreferences.model_validate({"version": 1}).food_recommendation is None
