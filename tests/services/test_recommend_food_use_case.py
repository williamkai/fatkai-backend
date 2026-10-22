import asyncio
import threading
from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from app.features.nutrition.models import FoodItem, FoodVendorItem
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.repositories.food_item_repo import RecommendationCandidateFilter
from app.features.nutrition.schemas.food_recommendation_schema import FoodRecommendationRequest
from app.features.nutrition.use_cases import recommend_food as recommend_food_module
from app.features.nutrition.use_cases.recommend_food import RecommendFoodUseCase
from app.features.nutrition.utils.recommendation_engine import (
    BundleSolver,
    Candidate,
    EngineResult,
    RangeValues,
    SearchLimits,
)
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


async def test_execute_given_no_candidates_will_return_empty_bundles_with_template_warning_and_empty_pool_group() -> (
    None
):
    use_case, _ = _use_case([])

    result = await use_case.execute(_request())

    assert result.bundles == []
    assert [(p.template_index, p.slot_index, p.items) for p in result.pools] == [(0, 0, [])]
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


def _categorized(food_id: int, category_id: int | None, calories: str = "100") -> FoodItem:
    return _food(food_id, category_id=category_id, calories=Decimal(calories))


async def test_execute_given_slots_with_different_categories_will_query_union_once_and_fill_each_by_own() -> None:
    # 違反某 Slot 分類的食物 id 刻意較小：漏套任一 Slot 的篩選，正規排序下它們必定進入候選帶
    foods = [
        _categorized(1, 20),
        _categorized(2, 20),
        _categorized(3, 10),
        _categorized(4, 10),
        _categorized(5, None),
        _categorized(11, 10),
        _categorized(12, 10),
        _categorized(21, 20),
        _categorized(22, 20),
    ]
    use_case, repo = _use_case(foods)
    request = _request(templates=[{"slots": [{"category_ids": [10]}, {"category_ids": [20]}]}], bundle_count=10)

    result = await use_case.execute(request)

    repo.list_recommendation_candidates.assert_awaited_once()
    assert repo.list_recommendation_candidates.await_args.args[0].include_category_ids == frozenset({10, 20})
    assert result.bundles
    for bundle in result.bundles:
        assert [card.category_id for card in bundle.items] == [10, 20]
    assert {bundle.items[0].food_id for bundle in result.bundles} <= {3, 4, 11, 12}
    assert {bundle.items[1].food_id for bundle in result.bundles} <= {1, 2, 21, 22}


async def test_execute_given_any_unrestricted_slot_will_not_restrict_the_query_but_still_fill_by_category() -> None:
    foods = [_categorized(1, 20), _categorized(2, 20), _categorized(3, 10), _categorized(4, 10), _categorized(5, None)]
    use_case, repo = _use_case(foods)
    request = _request(templates=[{"slots": [{"category_ids": [10]}, {}]}], bundle_count=10)

    result = await use_case.execute(request)

    assert repo.list_recommendation_candidates.await_args.args[0].include_category_ids is None
    assert result.bundles
    assert {bundle.items[0].food_id for bundle in result.bundles} <= {
        3,
        4,
    }  # 較小 id 的 1、2 屬其他分類，不得進第一個 Slot
    assert all(bundle.items[1].food_id != bundle.items[0].food_id for bundle in result.bundles)


async def test_execute_given_multiple_templates_will_label_template_index_and_generate_bundle_count_each() -> None:
    foods = [_categorized(food_id, 10) for food_id in range(1, 41)]
    use_case, _ = _use_case(foods)
    request = _request(templates=[{"slots": [{}]}, {"slots": [{}, {}]}, {"slots": [{}]}], bundle_count=3, seed=9)

    result = await use_case.execute(request)

    by_template = {index: [b for b in result.bundles if b.template_index == index] for index in range(3)}
    assert [len(by_template[index]) for index in range(3)] == [3, 3, 3]
    assert [len(b.items) for b in by_template[1]] == [2, 2, 2]
    assert [b.template_index for b in result.bundles] == [0, 0, 0, 1, 1, 1, 2, 2, 2]


async def test_execute_given_multiple_templates_will_prefix_template_warnings_and_single_only_when_no_bundle() -> None:
    use_case, _ = _use_case([])
    found_case, _ = _use_case([_food(1)])

    single_empty = await use_case.execute(_request())
    single_found = await found_case.execute(_request(bundle_count=2))
    multi = await use_case.execute(_request(templates=[{"slots": [{}]}, {"slots": [{}]}]))

    assert single_empty.warnings[0].startswith("Template 0：")
    assert single_found.warnings and not single_found.warnings[0].startswith("Template")
    assert [w.split("：")[0] for w in multi.warnings] == ["Template 0", "Template 1"]


async def test_execute_given_multi_slot_totals_will_sum_package_nutrition_of_all_items() -> None:
    foods = [_categorized(1, 10, "100"), _categorized(2, 20, "250.5")]
    use_case, _ = _use_case(foods)
    request = _request(
        templates=[{"slots": [{"category_ids": [10]}, {"category_ids": [20]}]}],
        nutrient_ranges={"calories": {"min": "350.5", "max": "350.5"}},
    )

    result = await use_case.execute(request)

    assert len(result.bundles) == 1
    assert result.bundles[0].totals.calories == Decimal("350.5")


# ─────────────────────────────────────────────────────────────────────────────
# 運算保險：thread 執行、節點數上限、逾時
# ─────────────────────────────────────────────────────────────────────────────

_THREE_SLOTS: dict[str, Any] = {"templates": [{"slots": [{}, {}, {}]}]}


async def test_execute_given_engine_blocked_in_worker_will_let_event_loop_advance_meanwhile() -> None:
    use_case, _ = _use_case([_food(1)])
    engine_started = threading.Event()
    release_engine = threading.Event()
    engine_threads: list[int] = []
    real = recommend_food_module.recommend_template

    def blocking_engine(
        slots: Sequence[Sequence[Candidate]],
        ranges: RangeValues,
        bundle_count: int,
        seed: int,
        solver: BundleSolver | None = None,
        limits: SearchLimits | None = None,
        max_quantity: int = 1,
    ) -> EngineResult:
        engine_threads.append(threading.get_ident())
        engine_started.set()
        assert release_engine.wait(timeout=5)  # 等事件迴圈確認已前進才放行；逾時視為事件迴圈被占住
        return real(slots, ranges, bundle_count, seed, solver, limits, max_quantity)

    with patch.object(recommend_food_module, "recommend_template", blocking_engine):
        execution = asyncio.create_task(use_case.execute(_request()))
        while not engine_started.is_set():
            await asyncio.sleep(0)  # 讓出事件迴圈，直到 worker 開始執行
        await asyncio.sleep(0)  # worker 阻塞中，事件迴圈仍能排程其他協程
        assert not execution.done()  # worker 尚未完成，事件迴圈卻已前進到這裡
        release_engine.set()
        result = await asyncio.wait_for(execution, timeout=5)

    assert result.bundles
    assert engine_threads[0] != threading.get_ident()  # 退化成同步呼叫會在主 thread 執行


async def test_execute_given_node_cap_will_return_found_bundles_with_truncation_warning() -> None:
    foods = [_food(i, calories=Decimal(100 + i)) for i in range(1, 9)]
    use_case, _ = _use_case(foods)
    use_case.max_nodes = 12

    result = await use_case.execute(_request(**_THREE_SLOTS, seed=1, bundle_count=3))

    assert result.bundles
    assert any("截斷" in w for w in result.warnings)
    assert all(len(b.items) == 3 for b in result.bundles)


async def test_execute_given_same_seed_and_node_cap_will_truncate_identically() -> None:
    foods = [_food(i, calories=Decimal(100 + i)) for i in range(1, 9)]
    first_case, _ = _use_case(foods)
    second_case, _ = _use_case(foods)
    first_case.max_nodes = second_case.max_nodes = 40

    first = await first_case.execute(_request(**_THREE_SLOTS, seed=5))
    second = await second_case.execute(_request(**_THREE_SLOTS, seed=5))

    assert first.model_dump() == second.model_dump()
    assert any("截斷" in w for w in first.warnings)


async def test_execute_given_injected_clock_past_deadline_will_return_timeout_warning() -> None:
    foods = [_food(i) for i in range(1, 9)]
    use_case, _ = _use_case(foods)
    readings = iter([0.0])  # 第一次讀取建立 deadline，之後一律視為已超過
    use_case.clock = lambda: next(readings, 1_000.0)

    result = await use_case.execute(_request(**_THREE_SLOTS, seed=1))

    assert result.bundles == []
    assert any("逾時" in w for w in result.warnings)


async def test_execute_given_no_truncation_will_not_add_truncation_warning() -> None:
    use_case, _ = _use_case([_food(i) for i in range(1, 5)])

    result = await use_case.execute(_request(**_THREE_SLOTS, seed=1))

    assert result.bundles
    assert not any("截斷" in w or "逾時" in w for w in result.warnings)


async def test_execute_given_max_quantity_will_scale_totals_and_keep_single_package_card() -> None:
    use_case, _ = _use_case([_food(1, calories=Decimal("200"), total_servings=Decimal("1"))])

    result = await use_case.execute(
        _request(nutrient_ranges={"calories": {"min": "380", "max": "420"}}, max_quantity=3)
    )

    bundle = result.bundles[0]
    card = bundle.items[0]
    assert card.quantity == 2
    assert card.package_nutrition.calories == Decimal("200")
    assert bundle.totals.calories == Decimal("400")


async def test_execute_given_default_max_quantity_will_not_buy_multiple_packages() -> None:
    use_case, _ = _use_case([_food(1, calories=Decimal("200"), total_servings=Decimal("1"))])

    result = await use_case.execute(_request(nutrient_ranges={"calories": {"min": "380", "max": "420"}}))

    assert result.bundles == []
