"""食物推薦引擎（Recommendation Pool）：依 (Template, Slot) 分組、剔除單品超 max、以 seed 重現、納入 deadline。

資料一律確定：合格候選數與 pool_size 事先算好，斷言完整集合而不是「大概在裡面」。
"""

import random
from decimal import Decimal

import pytest

from app.features.nutrition.utils.recommendation_engine import (
    Candidate,
    NutrientValues,
    RangeBounds,
    RangeValues,
    SearchLimits,
    Truncation,
    build_candidate,
    build_pools,
    recommend_template,
)

pytestmark = pytest.mark.unit

_UNLIMITED = 10**9


def _cand(food_id: int, calories: str, protein: str = "1") -> Candidate:
    values = NutrientValues(Decimal(calories), Decimal(protein), Decimal("1"), Decimal("1"))
    return build_candidate(food_id, values, Decimal("1"))


def _cal_max(maximum: str) -> RangeValues:
    return RangeValues(calories=RangeBounds(None, Decimal(maximum)))


class _StepClock:
    """每被讀取一次前進 1.0，讓逾時點與讀取次數一一對應。"""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


def test_build_pools_given_items_over_max_will_drop_them_and_keep_exact_set() -> None:
    slot = [_cand(1, "100"), _cand(2, "500"), _cand(3, "300"), _cand(4, "301"), _cand(5, "1000")]

    outcome = build_pools([[slot]], _cal_max("300"), pool_size=50, seed=1)

    assert outcome.pools == {(0, 0): (1, 3)}  # 300 含邊界；整包超過 max 的 2、4、5 全剔除
    assert outcome.warnings == ()
    assert outcome.truncation is None


def test_build_pools_given_no_max_will_not_drop_anything_even_when_min_unmet() -> None:
    slot = [_cand(1, "1"), _cand(2, "2")]
    ranges = RangeValues(calories=RangeBounds(Decimal("500"), None))

    outcome = build_pools([[slot]], ranges, pool_size=50, seed=1)

    assert outcome.pools == {(0, 0): (1, 2)}  # Pool 不要求單品達標 min


def test_build_pools_given_more_candidates_than_pool_size_will_return_exactly_pool_size() -> None:
    slot = [_cand(food_id, "10") for food_id in range(1, 61)]

    outcome = build_pools([[slot]], RangeValues(), pool_size=20, seed=3)

    ids = outcome.pools[(0, 0)]
    assert len(ids) == 20
    assert len(set(ids)) == 20
    assert set(ids) <= set(range(1, 61))
    assert list(ids) == sorted(ids)


def test_build_pools_given_fewer_candidates_than_pool_size_will_return_all_of_them() -> None:
    slot = [_cand(food_id, "10") for food_id in range(1, 8)]

    outcome = build_pools([[slot]], RangeValues(), pool_size=50, seed=3)

    assert outcome.pools[(0, 0)] == tuple(range(1, 8))


def test_build_pools_given_same_seed_will_ignore_candidate_input_order() -> None:
    slot = [_cand(food_id, "10") for food_id in range(1, 61)]
    shuffled = list(slot)
    random.Random(99).shuffle(shuffled)

    first = build_pools([[slot]], RangeValues(), pool_size=20, seed=7)
    second = build_pools([[shuffled]], RangeValues(), pool_size=20, seed=7)

    assert first == second


def test_build_pools_given_different_seeds_will_be_able_to_differ() -> None:
    slot = [_cand(food_id, "10") for food_id in range(1, 61)]

    drawn = {build_pools([[slot]], RangeValues(), pool_size=5, seed=seed).pools[(0, 0)] for seed in range(10)}

    assert len(drawn) > 1


def test_build_pools_given_templates_and_slots_will_group_by_each_slot_own_candidates() -> None:
    template_a = [[_cand(1, "10"), _cand(2, "10")], [_cand(3, "10")]]
    template_b = [[_cand(4, "10"), _cand(5, "999")]]

    outcome = build_pools([template_a, template_b], _cal_max("100"), pool_size=50, seed=1)

    assert outcome.pools == {(0, 0): (1, 2), (0, 1): (3,), (1, 0): (4,)}


def test_build_pools_given_empty_slot_will_still_emit_empty_group() -> None:
    outcome = build_pools([[[_cand(1, "999")]]], _cal_max("100"), pool_size=50, seed=1)

    assert outcome.pools == {(0, 0): ()}


def test_build_pools_given_bundle_seed_will_not_consume_bundle_random_stream() -> None:
    """Pool 另用獨立亂數：先抽 Pool 再算 Bundle，Bundle 與沒抽 Pool 時完全相同。"""
    slots = [[_cand(food_id, "10") for food_id in range(1, 41)] for _ in range(2)]
    baseline = recommend_template(slots, RangeValues(), bundle_count=5, seed=11)

    build_pools([slots], RangeValues(), pool_size=50, seed=11)
    after_pools = recommend_template(slots, RangeValues(), bundle_count=5, seed=11)

    assert after_pools == baseline


def test_build_pools_given_deadline_mid_way_will_keep_finished_groups_and_warn_truncation() -> None:
    slots = [[_cand(food_id, "10")] for food_id in range(1, 4)]
    limits = SearchLimits(max_nodes=_UNLIMITED, deadline=2.5, clock=_StepClock())  # 前兩個 Slot 前通過，第 3 個前逾時

    outcome = build_pools([slots], RangeValues(), pool_size=50, seed=1, limits=limits)

    assert set(outcome.pools) == {(0, 0), (0, 1)}
    assert outcome.truncation is Truncation.TIMEOUT
    assert len(outcome.warnings) == 1
    assert "逾時" in outcome.warnings[0]
    assert "2" in outcome.warnings[0]
    assert "3" in outcome.warnings[0]


def test_build_pools_given_deadline_already_passed_will_return_no_groups_and_warn() -> None:
    limits = SearchLimits(max_nodes=_UNLIMITED, deadline=0.5, clock=_StepClock())

    outcome = build_pools([[[_cand(1, "10")]]], RangeValues(), pool_size=50, seed=1, limits=limits)

    assert outcome.pools == {}
    assert outcome.truncation is Truncation.TIMEOUT
    assert "逾時" in outcome.warnings[0]


def test_build_pools_given_no_limits_will_never_truncate() -> None:
    outcome = build_pools([[[_cand(1, "10")]]], RangeValues(), pool_size=50, seed=1, limits=None)

    assert outcome.truncation is None


def _pack(food_id: int, servings: str, **per_serving: str) -> Candidate:
    """每份營養素 × 份數；未給的營養素每份 1。"""
    values = NutrientValues(
        Decimal(per_serving.get("calories", "1")),
        Decimal(per_serving.get("protein", "1")),
        Decimal(per_serving.get("fat", "1")),
        Decimal(per_serving.get("carbohydrates", "1")),
    )
    return build_candidate(food_id, values, Decimal(servings))


def test_build_pools_given_serving_under_max_but_package_over_will_judge_by_package() -> None:
    slot = [
        _pack(1, "2", calories="300"),  # 每份 300 未超，整包 600 > 500 → 剔除
        _pack(2, "1", calories="300"),  # 整包 300
        _pack(3, "2", calories="250"),  # 整包 500，含邊界
        _pack(4, "2", calories="251"),  # 整包 502 → 剔除
        _pack(5, "0.5", calories="900"),  # 每份 900 超標，但整包 450 合格
    ]

    outcome = build_pools([[slot]], _cal_max("500"), pool_size=50, seed=1)

    assert outcome.pools == {(0, 0): (2, 3, 5)}


@pytest.mark.parametrize("nutrient", ["protein", "fat", "carbohydrates"])
def test_build_pools_given_only_one_macro_over_max_will_drop_exactly_that_item(nutrient: str) -> None:
    ranges = RangeValues(**{nutrient: RangeBounds(None, Decimal("10"))})
    slot = [
        _pack(1, "2", **{nutrient: "5"}),  # 整包 10，含邊界 → 保留
        _pack(2, "2", **{nutrient: "6"}),  # 每份 6 未超，整包 12 > 10 → 剔除
        _pack(3, "1", **{nutrient: "11"}),  # 單份即超標 → 剔除
        _pack(4, "1", calories="9999"),  # 只有未設 max 的熱量很大 → 保留
        _pack(5, "1", **{nutrient: "10"}),  # 整包 10 → 保留
    ]

    outcome = build_pools([[slot]], ranges, pool_size=50, seed=1)

    assert outcome.pools == {(0, 0): (1, 4, 5)}
