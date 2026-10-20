"""食物推薦 Use Case（Recommendation Pool）：分組、單品超 max 剔除、pool_size、seed 重現、不污染 Bundle、逾時、提示。

資料一律確定（食物數、分類、營養素都事先算好），斷言完整的 food_id 集合。
"""

from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.features.nutrition.models import FoodItem, FoodVendorItem
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.schemas.food_recommendation_schema import (
    FoodRecommendationRequest,
    FoodRecommendationResult,
)
from app.features.nutrition.use_cases.recommend_food import RecommendFoodUseCase
from tests.utility.factory import build_food_item, build_food_vendor

pytestmark = pytest.mark.unit

_ONE_SLOT: dict[str, Any] = {"templates": [{"slots": [{}]}]}


def _request(**overrides: Any) -> FoodRecommendationRequest:
    return FoodRecommendationRequest.model_validate({**_ONE_SLOT, **overrides})


def _food(food_id: int, calories: str = "100", category_id: int | None = None, **kwargs: Any) -> FoodItem:
    food = build_food_item(
        name=f"食物{food_id}", id=food_id, brand="品牌", calories=Decimal(calories), category_id=category_id, **kwargs
    )
    vendor = build_food_vendor(code=f"v{food_id}", name="全家")
    vendor.id = food_id
    food.vendor_items = [FoodVendorItem(vendor=vendor)]
    return food


def _use_case(foods: list[FoodItem]) -> RecommendFoodUseCase:
    repo = AsyncMock(spec=FoodItemRepository)
    repo.list_recommendation_candidates.return_value = foods
    repo.count_allergen_unknown_excluded.return_value = 0
    return RecommendFoodUseCase(food_item_repo=repo)


def _pool_ids(result: FoodRecommendationResult) -> dict[tuple[int, int], list[int]]:
    return {(p.template_index, p.slot_index): [i.food_id for i in p.items] for p in result.pools}


async def test_execute_given_item_over_max_will_exclude_it_from_pool_but_keep_exact_remaining_set() -> None:
    foods = [_food(1, "100"), _food(2, "600"), _food(3, "500"), _food(4, "501"), _food(5, "900")]
    use_case = _use_case(foods)

    result = await use_case.execute(_request(nutrient_ranges={"calories": {"max": "500"}}, seed=1))

    assert _pool_ids(result) == {(0, 0): [1, 3]}


async def test_execute_given_no_pool_size_will_default_to_20_and_given_large_will_cap_at_request_value() -> None:
    use_case = _use_case([_food(food_id) for food_id in range(1, 61)])

    default = await use_case.execute(_request(seed=1))
    fifty = await use_case.execute(_request(seed=1, pool_size=50))
    five = await use_case.execute(_request(seed=1, pool_size=5))

    assert len(default.pools[0].items) == 20
    assert len(fifty.pools[0].items) == 50
    assert len(five.pools[0].items) == 5


async def test_execute_given_fewer_foods_than_pool_size_will_return_all_qualified() -> None:
    use_case = _use_case([_food(food_id) for food_id in range(1, 8)])

    result = await use_case.execute(_request(seed=1))

    assert _pool_ids(result) == {(0, 0): [1, 2, 3, 4, 5, 6, 7]}


async def test_execute_given_same_seed_will_return_same_pools_regardless_of_repository_order() -> None:
    foods = [_food(food_id) for food_id in range(1, 61)]

    first = await _use_case(foods).execute(_request(seed=5))
    second = await _use_case(foods[::-1]).execute(_request(seed=5))

    assert first.pools == second.pools
    assert first.model_dump() == second.model_dump()


async def test_execute_given_different_seeds_will_be_able_to_draw_different_pools() -> None:
    use_case = _use_case([_food(food_id) for food_id in range(1, 61)])

    drawn = {tuple(_pool_ids(await use_case.execute(_request(seed=s, pool_size=5)))[(0, 0)]) for s in range(10)}

    assert len(drawn) > 1


async def test_execute_given_pool_size_will_not_change_bundles_or_their_warnings() -> None:
    foods = [_food(food_id, "100", category_id=10 if food_id % 2 else 20) for food_id in range(1, 61)]
    templates = [{"slots": [{}, {}]}, {"slots": [{"category_ids": [10]}]}]
    small = await _use_case(foods).execute(_request(templates=templates, seed=3, pool_size=1))
    large = await _use_case(foods).execute(_request(templates=templates, seed=3, pool_size=50))

    assert small.bundles == large.bundles
    assert small.bundles  # 兩邊都真的有 Bundle，比較才有意義
    assert small.warnings == large.warnings


async def test_execute_given_slots_with_different_categories_will_fill_each_pool_by_own_category() -> None:
    foods = [
        _food(1, category_id=20),
        _food(2, category_id=20),
        _food(3, category_id=10),
        _food(4, category_id=10),
        _food(5, category_id=None),
    ]
    use_case = _use_case(foods)
    templates = [{"slots": [{"category_ids": [10]}, {"category_ids": [20]}]}, {"slots": [{}]}]

    result = await use_case.execute(_request(templates=templates, seed=1))

    assert _pool_ids(result) == {(0, 0): [3, 4], (0, 1): [1, 2], (1, 0): [1, 2, 3, 4, 5]}
    assert [(p.template_index, p.slot_index) for p in result.pools] == [(0, 0), (0, 1), (1, 0)]


async def test_execute_given_slot_over_40_candidates_will_pool_from_all_not_from_the_sampled_40() -> None:
    use_case = _use_case([_food(food_id) for food_id in range(1, 61)])
    templates = [{"slots": [{}, {}]}]

    result = await use_case.execute(_request(templates=templates, seed=1, pool_size=50))

    assert len(result.pools[0].items) == 50  # Pool 不受窮舉的 40 上限影響
    assert any("縮小" in w for w in result.warnings)  # 候選被縮小仍有提示


async def test_execute_given_no_combo_will_return_200_shape_with_empty_bundles_pools_and_template_warning() -> None:
    foods = [_food(1, "100"), _food(2, "120"), _food(3, "130")]
    use_case = _use_case(foods)

    result = await use_case.execute(_request(nutrient_ranges={"calories": {"min": "1000"}}, seed=1))

    assert result.bundles == []
    assert _pool_ids(result) == {(0, 0): [1, 2, 3]}  # 單品不達標也在 Pool 內
    assert any(w.startswith("Template 0：") for w in result.warnings)


async def test_execute_given_only_second_template_has_no_combo_will_name_that_template() -> None:
    foods = [_food(1, "100", category_id=10), _food(2, "100", category_id=10)]
    use_case = _use_case(foods)
    templates = [{"slots": [{"category_ids": [10]}]}, {"slots": [{"category_ids": [99]}]}]

    result = await use_case.execute(_request(templates=templates, seed=1))

    assert {b.template_index for b in result.bundles} == {0}
    assert not any(w.startswith("Template 0") and "沒有任何" in w for w in result.warnings)
    assert any(w.startswith("Template 1：") and "沒有任何" in w for w in result.warnings)
    assert _pool_ids(result) == {(0, 0): [1, 2], (1, 0): []}


async def test_execute_given_pool_card_will_carry_package_serving_nutrition_and_total_servings() -> None:
    food = _food(1, "100", total_servings=Decimal("1.50"))
    use_case = _use_case([food])

    result = await use_case.execute(_request(seed=1))

    card = result.pools[0].items[0]
    assert card.total_servings == Decimal("1.50")
    assert card.serving_nutrition.calories == Decimal("100")
    assert card.package_nutrition.calories == Decimal("150.0")
    assert card.source_label == "全家｜品牌"


async def test_execute_given_deadline_passed_will_return_pools_done_so_far_with_truncation_warning() -> None:
    use_case = _use_case([_food(food_id) for food_id in range(1, 4)])
    readings = iter([0.0])  # 建立 deadline 後一律視為已逾時
    use_case.clock = lambda: next(readings, 1_000.0)

    result = await use_case.execute(_request(templates=[{"slots": [{}, {}]}], seed=1))

    assert result.pools == []
    assert sum("逾時" in w for w in result.warnings) >= 2  # Bundle 與 Pool 各一則
    assert any("候選池" in w for w in result.warnings)


async def test_execute_given_serving_under_max_but_package_over_will_judge_by_package() -> None:
    foods = [
        _food(1, "300", total_servings=Decimal("2")),  # 整包 600 > 500 → 剔除
        _food(2, "300", total_servings=Decimal("1")),
        _food(3, "250", total_servings=Decimal("2")),  # 整包 500，含邊界
        _food(4, "251", total_servings=Decimal("2")),  # 整包 502 → 剔除
        _food(5, "900", total_servings=Decimal("0.5")),  # 每份超標但整包 450 合格
    ]

    result = await _use_case(foods).execute(_request(nutrient_ranges={"calories": {"max": "500"}}, seed=1))

    assert _pool_ids(result) == {(0, 0): [2, 3, 5]}


@pytest.mark.parametrize("nutrient", ["protein", "fat", "carbohydrates"])
async def test_execute_given_only_one_macro_over_max_will_drop_exactly_that_item(nutrient: str) -> None:
    def food(food_id: int, servings: str, value: str) -> FoodItem:
        macro: dict[str, Any] = {nutrient: Decimal(value)}
        return _food(food_id, total_servings=Decimal(servings), **macro)

    foods = [
        food(1, "2", "5"),  # 整包 10，含邊界
        food(2, "2", "6"),  # 每份 6 未超，整包 12 > 10 → 剔除
        food(3, "1", "11"),  # 單份即超標 → 剔除
        _food(4, "9999", total_servings=Decimal("1")),  # 熱量很大但未設熱量 max → 保留
        food(5, "1", "10"),
    ]
    result = await _use_case(foods).execute(_request(nutrient_ranges={nutrient: {"max": "10"}}, seed=1))

    assert _pool_ids(result) == {(0, 0): [1, 4, 5]}
