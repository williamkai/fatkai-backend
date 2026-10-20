from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import UnsupportedRequestError
from app.features.nutrition.models import FoodItem, FoodVendorItem
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.repositories.food_item_repo import RecommendationCandidateFilter
from app.features.nutrition.schemas.food_recommendation_schema import FoodRecommendationRequest
from app.features.nutrition.use_cases.recommend_food import RecommendFoodUseCase
from tests.utility.factory import build_food_item, build_food_vendor

pytestmark = pytest.mark.unit

_ONE_SLOT: dict[str, Any] = {"templates": [{"slots": [{}]}]}


def _request(**overrides: Any) -> FoodRecommendationRequest:
    return FoodRecommendationRequest.model_validate({**_ONE_SLOT, **overrides})


def _food(food_id: int, **kwargs: Any) -> FoodItem:
    food = build_food_item(name=f"食物{food_id}", id=food_id, brand="品牌", **kwargs)
    vendor = build_food_vendor(code=f"v{food_id}", name="全家")
    vendor.id = food_id
    stale = build_food_vendor(code=f"s{food_id}", name="停用商", is_active=False)
    stale.id = food_id + 1000
    food.vendor_items = [FoodVendorItem(vendor=vendor), FoodVendorItem(vendor=stale)]
    return food


def _use_case(foods: list[FoodItem]) -> tuple[RecommendFoodUseCase, AsyncMock]:
    repo = AsyncMock(spec=FoodItemRepository)
    repo.list_recommendation_candidates.return_value = foods
    repo.count_allergen_unknown_excluded.return_value = 0
    return RecommendFoodUseCase(food_item_repo=repo), repo


@pytest.mark.parametrize(
    "overrides",
    [
        {"templates": [{"slots": [{}]}, {"slots": [{}]}]},
        {"templates": [{"slots": [{}, {}]}]},
    ],
)
async def test_execute_given_unsupported_shape_will_raise_422_before_querying(overrides: dict[str, Any]) -> None:
    use_case, repo = _use_case([_food(1)])

    with pytest.raises(UnsupportedRequestError) as raised:
        await use_case.execute(_request(**overrides))

    assert raised.value.status_code == 422
    repo.list_recommendation_candidates.assert_not_awaited()


async def test_execute_given_fractional_servings_will_share_one_package_value_across_card_and_totals() -> None:
    food = _food(1, calories=Decimal("1.1"), protein=Decimal("1.15"), total_servings=Decimal("1.50"))
    use_case, _ = _use_case([food])

    result = await use_case.execute(_request(nutrient_ranges={"calories": {"min": "1.7", "max": "1.7"}}))

    bundle = result.bundles[0]
    card = bundle.items[0]
    assert card.package_nutrition.calories == Decimal("1.7")
    assert card.package_nutrition.protein == Decimal("1.73")
    assert bundle.totals == card.package_nutrition
    assert card.serving_nutrition.calories == Decimal("1.1")
    assert card.total_servings == Decimal("1.50")


async def test_execute_given_vendors_will_label_source_with_active_vendors_only() -> None:
    use_case, _ = _use_case([_food(1)])

    result = await use_case.execute(_request())

    assert result.bundles[0].items[0].source_label == "全家｜品牌"


async def test_execute_given_no_candidates_will_return_empty_bundles_with_warning_and_empty_pools() -> None:
    use_case, _ = _use_case([])

    result = await use_case.execute(_request())

    assert result.bundles == []
    assert result.pools == []
    assert result.warnings


async def test_execute_given_seed_will_echo_including_zero_and_given_none_will_generate() -> None:
    use_case, _ = _use_case([_food(1)])

    assert (await use_case.execute(_request(seed=0))).seed == 0
    assert (await use_case.execute(_request(seed=7))).seed == 7
    assert (await use_case.execute(_request())).seed >= 0


async def test_execute_given_same_seed_will_return_same_bundles_regardless_of_repository_order() -> None:
    foods = [_food(food_id) for food_id in range(1, 31)]
    ordered, _ = _use_case(foods)
    reversed_, _ = _use_case(foods[::-1])

    first = await ordered.execute(_request(seed=5, bundle_count=3))
    second = await reversed_.execute(_request(seed=5, bundle_count=3))

    assert [[i.food_id for i in b.items] for b in first.bundles] == [
        [i.food_id for i in b.items] for b in second.bundles
    ]


async def test_execute_given_filters_and_slot_categories_will_pass_criteria_to_repository() -> None:
    use_case, repo = _use_case([_food(1)])
    request = _request(
        templates=[{"slots": [{"category_ids": [1, 2]}]}],
        filters={
            "category_ids": [2, 3],
            "exclude_category_ids": [9],
            "vendor_ids": [4],
            "exclude_vendor_ids": [5],
            "channels": ["convenience_store"],
            "exclude_channels": ["supermarket"],
            "exclude_allergens": ["peanut"],
        },
    )

    await use_case.execute(request)

    repo.list_recommendation_candidates.assert_awaited_once_with(
        RecommendationCandidateFilter(
            include_category_ids=frozenset({2}),  # Slot 與 filters 的分類取交集
            exclude_category_ids=frozenset({9}),
            vendor_ids=frozenset({4}),
            exclude_vendor_ids=frozenset({5}),
            channels=frozenset({"convenience_store"}),
            exclude_channels=frozenset({"supermarket"}),
            exclude_allergens=frozenset({"peanut"}),
        )
    )


async def test_execute_given_only_slot_categories_will_use_them_as_include_filter() -> None:
    use_case, repo = _use_case([_food(1)])

    await use_case.execute(_request(templates=[{"slots": [{"category_ids": [7]}]}]))

    criteria = repo.list_recommendation_candidates.await_args.args[0]
    assert criteria.include_category_ids == frozenset({7})


async def test_execute_given_disjoint_category_filters_will_query_nothing_matching() -> None:
    use_case, repo = _use_case([])

    result = await use_case.execute(
        _request(templates=[{"slots": [{"category_ids": [1]}]}], filters={"category_ids": [2]})
    )

    criteria = repo.list_recommendation_candidates.await_args.args[0]
    assert criteria.include_category_ids == frozenset()
    assert result.bundles == []


async def test_execute_given_allergen_unknown_excluded_will_warn_with_count() -> None:
    use_case, repo = _use_case([_food(1)])
    repo.count_allergen_unknown_excluded.return_value = 3

    result = await use_case.execute(_request(filters={"exclude_allergens": ["peanut"]}))

    assert any("3" in warning and "過敏原" in warning for warning in result.warnings)


async def test_execute_given_no_allergen_exclusion_will_not_count_or_warn() -> None:
    use_case, repo = _use_case([_food(1)])

    result = await use_case.execute(_request())

    repo.count_allergen_unknown_excluded.assert_not_awaited()
    assert all("過敏原" not in warning for warning in result.warnings)


async def test_execute_given_zero_unknown_excluded_will_not_warn() -> None:
    use_case, _ = _use_case([_food(1)])

    result = await use_case.execute(_request(filters={"exclude_allergens": ["peanut"]}))

    assert all("過敏原" not in warning for warning in result.warnings)
