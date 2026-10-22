"""食物推薦引擎（單 Slot）：只驗證公開輸入與輸出。"""

import random
from decimal import Decimal

import pytest

from app.features.nutrition.utils.recommendation_engine import (
    Candidate,
    NutrientValues,
    RangeBounds,
    RangeValues,
    build_candidate,
    expand_quantities,
    recommend_single_slot,
    recommend_template,
    sum_package,
)

pytestmark = pytest.mark.unit

_NO_RANGES = RangeValues()


def _values(calories: str, protein: str = "1", fat: str = "1", carbs: str = "1") -> NutrientValues:
    return NutrientValues(Decimal(calories), Decimal(protein), Decimal(fat), Decimal(carbs))


def _cand(food_id: int, calories: str, protein: str = "1", fat: str = "1", carbs: str = "1") -> Candidate:
    return build_candidate(food_id, _values(calories, protein, fat, carbs), Decimal("1"))


def _bounds(minimum: str | None = None, maximum: str | None = None) -> RangeBounds:
    return RangeBounds(Decimal(minimum) if minimum else None, Decimal(maximum) if maximum else None)


def _ids(result_bundles: tuple[tuple[int, ...], ...]) -> list[int]:
    return [bundle[0] for bundle in result_bundles]


def test_build_candidate_given_fractional_servings_will_round_half_up_once() -> None:
    candidate = build_candidate(1, _values("1.1", "1.15", "0.01", "2.50"), Decimal("1.50"))

    assert candidate.package == _values("1.7", "1.73", "0.02", "3.75")
    assert candidate.serving == _values("1.1", "1.15", "0.01", "2.50")


def test_sum_package_given_single_candidate_will_equal_its_package_nutrition() -> None:
    candidate = build_candidate(1, _values("1.1", "1.15", "0.01", "2.50"), Decimal("1.50"))

    assert sum_package([candidate]) == candidate.package


def test_recommend_given_range_boundaries_will_include_equal_and_exclude_outside() -> None:
    candidates = [_cand(1, "99.9"), _cand(2, "100"), _cand(3, "200"), _cand(4, "200.1")]
    ranges = RangeValues(calories=_bounds("100", "200"))

    result = recommend_single_slot(candidates, ranges, bundle_count=10, seed=1)

    assert _ids(result.bundles) == [2]  # 100、200 皆為邊界合格；N=2 → 帶寬 1，取分數較低（同為邊緣）且 id 較小者


def test_recommend_given_package_servings_will_filter_by_package_not_per_serving() -> None:
    package_over = build_candidate(1, _values("300"), Decimal("2.00"))
    package_ok = build_candidate(2, _values("150"), Decimal("2.00"))

    result = recommend_single_slot(
        [package_over, package_ok], RangeValues(calories=_bounds(maximum="400")), bundle_count=5, seed=1
    )

    assert _ids(result.bundles) == [2]


def test_recommend_given_protein_weight_will_rank_protein_deviation_worse_than_calories() -> None:
    ranges = RangeValues(calories=_bounds("100", "300"), protein=_bounds("10", "30"))
    protein_at_edge = _cand(1, "200", protein="30")  # 偏差 1 × 權重 2
    calories_at_edge = _cand(2, "300", protein="20")  # 偏差 1 × 權重 1
    mid_worse = _cand(3, "300", protein="30")  # 偏差 1 + 2，最差

    result = recommend_single_slot([protein_at_edge, calories_at_edge, mid_worse], ranges, bundle_count=1, seed=1)

    assert _ids(result.bundles) == [2]


def test_recommend_given_one_sided_range_will_prefer_values_near_the_bound() -> None:
    ranges = RangeValues(protein=_bounds(minimum="30"))

    result = recommend_single_slot(
        [_cand(1, "100", protein="60"), _cand(2, "100", protein="31"), _cand(3, "100", protein="45")],
        ranges,
        bundle_count=1,
        seed=1,
    )

    assert _ids(result.bundles) == [2]


def test_recommend_given_zero_bound_will_not_divide_by_zero() -> None:
    ranges = RangeValues(fat=_bounds(maximum="0"), carbohydrates=_bounds("0", "0"))
    candidates = [_cand(1, "100", fat="0", carbs="0"), _cand(2, "100", fat="1", carbs="0")]

    result = recommend_single_slot(candidates, ranges, bundle_count=5, seed=1)

    assert _ids(result.bundles) == [1]


def test_recommend_given_min_equals_max_will_score_zero_deviation() -> None:
    ranges = RangeValues(calories=_bounds("200", "200"))

    result = recommend_single_slot([_cand(2, "200"), _cand(1, "201")], ranges, bundle_count=5, seed=1)

    assert _ids(result.bundles) == [2]


def test_recommend_given_no_ranges_will_tie_all_and_let_seed_decide_who_enters_band() -> None:
    candidates = [_cand(food_id, "100") for food_id in (7, 3, 5)]  # 帶寬 1，全部同分

    picked = [_ids(recommend_single_slot(candidates, _NO_RANGES, bundle_count=1, seed=s).bundles)[0] for s in range(30)]

    assert set(picked) == {3, 5, 7}


@pytest.mark.parametrize(("qualified", "band"), [(1, 1), (3, 1), (4, 2), (10, 3), (11, 4), (30, 9)])
def test_recommend_given_qualified_count_will_use_top_thirty_percent_band(qualified: int, band: int) -> None:
    candidates = [_cand(food_id, "100") for food_id in range(1, qualified + 1)]

    result = recommend_single_slot(candidates, _NO_RANGES, bundle_count=10, seed=1)

    assert len(result.bundles) == min(10, band)
    assert set(_ids(result.bundles)) <= set(range(1, qualified + 1))


def test_recommend_given_enough_band_will_return_requested_count_without_warning() -> None:
    candidates = [_cand(food_id, "100") for food_id in range(1, 11)]

    result = recommend_single_slot(candidates, _NO_RANGES, bundle_count=3, seed=1)

    assert len(result.bundles) == 3
    assert result.warnings == ()


def test_recommend_given_band_smaller_than_bundle_count_will_warn_without_recomputing_band() -> None:
    candidates = [_cand(food_id, "100") for food_id in range(1, 4)]

    result = recommend_single_slot(candidates, _NO_RANGES, bundle_count=5, seed=1)

    assert len(result.bundles) == 1
    assert len(result.warnings) == 1
    assert "1 組" in result.warnings[0]


@pytest.mark.parametrize("candidates", [[], [_cand(1, "999")]])
def test_recommend_given_no_qualified_candidate_will_return_empty_with_warning(candidates: list[Candidate]) -> None:
    result = recommend_single_slot(candidates, RangeValues(calories=_bounds(maximum="100")), bundle_count=5, seed=1)

    assert result.bundles == ()
    assert len(result.warnings) == 1


def test_recommend_given_scored_candidates_will_only_pick_from_top_band() -> None:
    ranges = RangeValues(calories=_bounds("0", "1000"))
    candidates = [_cand(food_id, str(food_id * 100)) for food_id in range(1, 10)]  # 越接近 500 越好
    best_three = {4, 5, 6}

    for seed in range(20):
        result = recommend_single_slot(candidates, ranges, bundle_count=3, seed=seed)
        assert set(_ids(result.bundles)) == best_three


def test_recommend_given_same_seed_and_shuffled_input_will_return_same_bundles() -> None:
    candidates = [_cand(food_id, str(food_id % 4), protein=str(food_id % 3)) for food_id in range(1, 41)]
    shuffled = candidates[:]
    random.Random(99).shuffle(shuffled)
    ranges = RangeValues(calories=_bounds("0", "5"))

    first = recommend_single_slot(candidates, ranges, bundle_count=3, seed=42)
    second = recommend_single_slot(shuffled, ranges, bundle_count=3, seed=42)

    assert first.bundles == second.bundles


def test_recommend_given_many_seeds_will_allow_different_bundles() -> None:
    candidates = [_cand(food_id, "100") for food_id in range(1, 31)]

    results = {recommend_single_slot(candidates, _NO_RANGES, bundle_count=3, seed=s).bundles for s in range(20)}

    assert len(results) > 1


def test_recommend_given_any_seed_will_not_repeat_a_food() -> None:
    candidates = [_cand(food_id, "100") for food_id in range(1, 31)]

    for seed in range(20):
        ids = _ids(recommend_single_slot(candidates, _NO_RANGES, bundle_count=9, seed=seed).bundles)
        assert len(ids) == len(set(ids)) == 9


def test_recommend_given_global_random_state_will_not_consume_it() -> None:
    candidates = [_cand(food_id, "100") for food_id in range(1, 31)]
    random.seed(1234)
    expected = random.random()
    random.seed(1234)

    recommend_single_slot(candidates, _NO_RANGES, bundle_count=3, seed=5)

    assert random.random() == expected


def test_recommend_template_given_one_package_enough_will_not_expand_quantity() -> None:
    result = recommend_template([[_cand(1, "400")]], RangeValues(calories=_bounds("300", "500")), 1, 1, max_quantity=3)

    assert result.bundles == ((1,),)
    assert result.quantities == ((1,),)


def test_recommend_template_given_one_package_too_small_will_buy_multiple_packages() -> None:
    ranges = RangeValues(calories=_bounds("380", "420"))

    result = recommend_template([[_cand(1, "200")]], ranges, 1, 1, max_quantity=3)

    assert result.bundles == ((1,),)
    assert result.quantities == ((2,),)


def test_recommend_template_given_max_quantity_one_will_not_expand() -> None:
    ranges = RangeValues(calories=_bounds("380", "420"))

    result = recommend_template([[_cand(1, "200")]], ranges, 1, 1)

    assert result.bundles == ()
    assert result.quantities == ()


def test_recommend_template_given_quantity_exceeds_max_will_exclude_food() -> None:
    ranges = RangeValues(calories=_bounds("580", "620"))

    result = recommend_template([[_cand(1, "100")]], ranges, 1, 1, max_quantity=3)

    assert result.bundles == ()


def test_recommend_single_slot_given_several_qualifying_quantities_will_keep_fewest_packages() -> None:
    ranges = RangeValues(calories=_bounds("400", "1000"))
    candidates = expand_quantities([_cand(1, "200")], 3)

    result = recommend_single_slot(candidates, ranges, 5, 1)

    assert result.bundles == ((1,),)
    assert result.quantities == ((2,),)


def test_recommend_single_slot_given_no_ranges_will_cover_foods_beyond_smallest_id_band_across_seeds() -> None:
    candidates = [_cand(food_id, "100") for food_id in range(1, 101)]
    band_edge = 30  # 100 筆 × 30% = 帶寬 30；舊行為只會抽到 food_id <= 30

    seen = {
        food_id
        for seed in range(40)
        for food_id in _ids(recommend_single_slot(candidates, _NO_RANGES, bundle_count=5, seed=seed).bundles)
    }

    assert max(seen) > band_edge
    assert any(food_id > 60 for food_id in seen)


def test_recommend_single_slot_given_no_ranges_and_same_seed_will_return_identical_result() -> None:
    candidates = [_cand(food_id, "100") for food_id in range(1, 101)]

    first = recommend_single_slot(candidates, _NO_RANGES, bundle_count=5, seed=9)
    second = recommend_single_slot(list(reversed(candidates)), _NO_RANGES, bundle_count=5, seed=9)

    assert first == second
