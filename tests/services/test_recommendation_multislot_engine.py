"""食物推薦引擎（多 Slot）：窮舉加剪枝、Slot 候選上限、食物重複使用上限。

剪枝是否生效以確定性的「展開節點數」斷言，不比時鐘；可行集合與暴力窮舉比對，避免剪枝誤殺。
"""

import itertools
import random
from decimal import Decimal

import pytest

from app.features.nutrition.constants import RECOMMEND_MAX_FOOD_USES, RECOMMEND_SLOT_CANDIDATE_MAX
from app.features.nutrition.utils.recommendation_engine import (
    Candidate,
    NutrientValues,
    PruningBundleSolver,
    RangeBounds,
    RangeValues,
    build_candidate,
    recommend_single_slot,
    recommend_template,
    sum_package,
)

pytestmark = pytest.mark.unit

_NO_RANGES = RangeValues()


def _cand(food_id: int, calories: str, protein: str = "1") -> Candidate:
    values = NutrientValues(Decimal(calories), Decimal(protein), Decimal("1"), Decimal("1"))
    return build_candidate(food_id, values, Decimal("1"))


def _bounds(minimum: str | None = None, maximum: str | None = None) -> RangeBounds:
    return RangeBounds(Decimal(minimum) if minimum else None, Decimal(maximum) if maximum else None)


def _cal_ranges(minimum: str | None = None, maximum: str | None = None) -> RangeValues:
    return RangeValues(calories=_bounds(minimum, maximum))


def _brute_force(slots: list[list[Candidate]], ranges: RangeValues) -> set[tuple[int, ...]]:
    """不剪枝的參考實作：全部組合逐一檢查，只用公開的 sum_package 與範圍判斷。"""
    feasible: set[tuple[int, ...]] = set()
    for combo in itertools.product(*slots):
        ids = tuple(c.food_id for c in combo)
        total = sum_package(combo)
        if len(set(ids)) != len(ids):
            continue
        if all(
            (b.minimum is None or v >= b.minimum) and (b.maximum is None or v <= b.maximum)
            for v, b in (
                (total.calories, ranges.calories),
                (total.protein, ranges.protein),
                (total.fat, ranges.fat),
                (total.carbohydrates, ranges.carbohydrates),
            )
        ):
            feasible.add(ids)
    return feasible


def _random_slots(rng: random.Random, slot_count: int) -> list[list[Candidate]]:
    """各 Slot 之間刻意共用部分 food_id，才測得到「同組不重複」。"""
    return [
        [_cand(food_id, str(rng.randint(0, 300)), str(rng.randint(0, 40))) for food_id in rng.sample(range(1, 16), 8)]
        for _ in range(slot_count)
    ]


@pytest.mark.parametrize("seed", range(12))
def test_solver_given_random_instances_will_match_brute_force_feasible_set(seed: int) -> None:
    rng = random.Random(seed)
    slots = _random_slots(rng, slot_count=rng.choice([2, 3]))
    ranges = RangeValues(
        calories=_bounds(str(rng.randint(100, 300)), str(rng.randint(400, 700))),
        protein=_bounds(str(rng.randint(10, 40)), str(rng.randint(60, 100))),
    )

    outcome = PruningBundleSolver().enumerate_feasible(slots, ranges)

    found = {tuple(c.food_id for c in combo) for combo in outcome.combos}
    assert found == _brute_force(slots, ranges)
    assert len(found) == len(outcome.combos)


def test_solver_given_accumulated_max_will_prune_branches_and_count_exact_nodes() -> None:
    heavy = [_cand(food_id, "400") for food_id in range(1, 21)]
    light = [_cand(food_id, "100") for food_id in range(21, 41)]
    second = [_cand(food_id, "100") for food_id in range(101, 141)]
    ranges = _cal_ranges(maximum="450")

    outcome = PruningBundleSolver().enumerate_feasible([heavy + light, second], ranges)

    # 第一層 40 個節點；重的 20 個加上第二層最小值 100 已超過 450 → 不展開；輕的 20 個各展開 40 個
    assert outcome.nodes_expanded == 40 + 20 * 40
    assert len(outcome.combos) == 20 * 40
    full_tree = 40 + 40 * 40
    assert outcome.nodes_expanded < full_tree


def test_solver_given_unreachable_min_will_stop_at_first_slot() -> None:
    slots = [[_cand(food_id + 100 * slot, "10") for food_id in range(1, 41)] for slot in range(3)]

    outcome = PruningBundleSolver().enumerate_feasible(slots, _cal_ranges(minimum="1000"))

    # 剩餘 Slot 可達的最大值加起來也到不了下限，第一層 40 個節點後全部剪掉（不剪枝要 65640 個）
    assert outcome.nodes_expanded == 40
    assert outcome.combos == ()


def test_solver_given_same_food_in_two_slots_will_never_place_it_twice_in_a_group() -> None:
    shared = [_cand(1, "10"), _cand(2, "10")]

    outcome = PruningBundleSolver().enumerate_feasible([shared, shared], _NO_RANGES)

    assert {tuple(c.food_id for c in combo) for combo in outcome.combos} == {(1, 2), (2, 1)}


def test_recommend_template_given_single_feasible_combo_will_return_it_despite_band() -> None:
    staples = [_cand(1, "500"), _cand(2, "300"), _cand(3, "100"), _cand(4, "250"), _cand(5, "400")]
    sides = [_cand(11, "80"), _cand(12, "60"), _cand(13, "20"), _cand(14, "150"), _cand(15, "40")]
    drinks = [_cand(21, "7"), _cand(22, "500"), _cand(23, "35"), _cand(24, "45"), _cand(25, "2")]
    ranges = _cal_ranges(minimum="445", maximum="445")  # 250 + 150 + 45 是唯一解

    result = recommend_template([staples, sides, drinks], ranges, bundle_count=5, seed=3)

    assert result.bundles == ((4, 14, 24),)
    assert result.nodes_expanded < 5 + 25 + 125


def test_recommend_template_given_min_reachable_only_via_last_slot_will_not_prune_it_by_mistake() -> None:
    slot_a = [_cand(1, "10"), _cand(2, "10"), _cand(3, "10")]
    slot_b = [_cand(11, "10"), _cand(12, "10"), _cand(13, "10")]
    slot_c = [_cand(21, "10"), _cand(22, "10"), _cand(23, "200")]
    ranges = RangeValues(calories=_bounds("220", "220"))  # 只有第三 Slot 取 23 才可能湊到

    result = recommend_template([slot_a, slot_b, slot_c], ranges, bundle_count=10, seed=1)

    assert result.bundles  # 9 組可行解同分，候選帶 3 組；漏掉第三 Slot 的 23 就一組都湊不出來
    assert all(bundle[2] == 23 for bundle in result.bundles)


def test_recommend_template_given_scores_will_build_band_once_over_combinations() -> None:
    staples = [_cand(1, "0"), _cand(2, "0")]
    sides = [_cand(food_id, str((food_id - 10) * 100)) for food_id in range(11, 16)]  # 100..500
    ranges = _cal_ranges("0", "1000")  # 中心 500
    sure = {(1, 15), (2, 15)}  # N = 10 → 帶寬 3；(1, 14)、(2, 14) 同分搶最後一席，由 seed 決定

    for seed in range(15):
        result = recommend_template([staples, sides], ranges, bundle_count=3, seed=seed)
        assert sure < set(result.bundles) <= sure | {(1, 14), (2, 14)}
        assert len(result.bundles) == 3


def test_recommend_template_given_shared_food_will_cap_uses_across_bundles_and_warn() -> None:
    anchor = [_cand(1, "10")]
    sides = [_cand(food_id, "10") for food_id in range(10, 20)]  # N = 10 → 帶寬 3，三組都含食物 1

    result = recommend_template([anchor, sides], _NO_RANGES, bundle_count=5, seed=1)

    assert len(result.bundles) == RECOMMEND_MAX_FOOD_USES
    assert all(bundle[0] == 1 for bundle in result.bundles)
    assert len(result.warnings) == 1


@pytest.mark.parametrize("seed", range(10))
def test_recommend_template_given_any_seed_will_keep_every_food_within_use_cap(seed: int) -> None:
    rng = random.Random(seed)
    slots = _random_slots(rng, slot_count=3)

    result = recommend_template(slots, _NO_RANGES, bundle_count=10, seed=seed)

    uses = [food_id for bundle in result.bundles for food_id in bundle]
    assert max(uses.count(food_id) for food_id in set(uses)) <= RECOMMEND_MAX_FOOD_USES
    assert len(set(result.bundles)) == len(result.bundles)
    assert all(len(set(bundle)) == len(bundle) for bundle in result.bundles)


def test_recommend_template_given_oversized_slot_will_sample_to_cap_reproducibly_with_warning() -> None:
    big = [_cand(food_id, "10") for food_id in range(1, 101)]
    small = [_cand(500, "10")]

    first = recommend_template([big, small], _NO_RANGES, bundle_count=3, seed=7)
    replay = recommend_template([list(reversed(big)), small], _NO_RANGES, bundle_count=3, seed=7)
    other = {recommend_template([big, small], _NO_RANGES, bundle_count=3, seed=s).bundles for s in range(20)}

    assert first.nodes_expanded == RECOMMEND_SLOT_CANDIDATE_MAX * 2  # 第一層 40 個 + 第二層 40 × 1
    assert first.bundles == replay.bundles
    assert len(other) > 1
    assert any("抽樣" in warning for warning in first.warnings)


def test_recommend_template_given_slot_within_cap_will_not_sample_or_warn() -> None:
    slots = [[_cand(food_id, "10") for food_id in range(1, 41)], [_cand(500, "10")]]

    result = recommend_template(slots, _NO_RANGES, bundle_count=3, seed=7)

    assert result.nodes_expanded == 80
    assert not any("抽樣" in warning for warning in result.warnings)


def test_recommend_template_given_empty_slot_will_return_empty_with_warning() -> None:
    result = recommend_template([[_cand(1, "10")], []], _NO_RANGES, bundle_count=3, seed=1)

    assert result.bundles == ()
    assert len(result.warnings) == 1


def test_recommend_template_given_single_slot_will_keep_single_slot_behavior_without_cap() -> None:
    candidates = [_cand(food_id, str(food_id % 7)) for food_id in range(1, 201)]
    ranges = _cal_ranges("0", "5")

    for seed in range(5):
        expected = recommend_single_slot(candidates, ranges, bundle_count=4, seed=seed)
        assert recommend_template([candidates], ranges, bundle_count=4, seed=seed) == expected


def test_recommend_template_given_swapped_input_order_will_return_same_bundles() -> None:
    rng = random.Random(5)
    slots = _random_slots(rng, slot_count=3)
    shuffled = [random.Random(i).sample(slot, len(slot)) for i, slot in enumerate(slots)]
    ranges = _cal_ranges("200", "600")

    assert recommend_template(slots, ranges, 5, seed=11).bundles == recommend_template(shuffled, ranges, 5, 11).bundles


def test_recommend_template_given_package_servings_will_sum_package_values() -> None:
    doubled = build_candidate(1, NutrientValues(Decimal("100"), Decimal("1"), Decimal("1"), Decimal("1")), Decimal("2"))
    other = _cand(2, "50")

    over = recommend_template([[doubled], [other]], _cal_ranges(maximum="249.9"), bundle_count=3, seed=1)
    exact = recommend_template([[doubled], [other]], _cal_ranges(minimum="250", maximum="250"), bundle_count=3, seed=1)

    assert over.bundles == ()
    assert exact.bundles == ((1, 2),)


def test_recommend_template_given_no_ranges_will_cover_slot0_foods_beyond_smallest_id_band_across_seeds() -> None:
    first_slot = [_cand(food_id, "100") for food_id in range(1, 61)]
    second_slot = [_cand(1000, "50")]
    band_edge = 18  # 60 組 × 30% = 帶寬 18；舊行為第 0 個 Slot 只會取到 food_id <= 18

    seen = {
        bundle[0]
        for seed in range(40)
        for bundle in recommend_template([first_slot, second_slot], _NO_RANGES, bundle_count=3, seed=seed).bundles
    }

    assert max(seen) > band_edge
    assert any(food_id > 40 for food_id in seen)


def test_recommend_template_given_no_ranges_and_same_seed_will_return_identical_result() -> None:
    first_slot = [_cand(food_id, "100") for food_id in range(1, 61)]
    second_slot = [_cand(1000, "50")]

    first = recommend_template([first_slot, second_slot], _NO_RANGES, bundle_count=3, seed=9)
    second = recommend_template([list(reversed(first_slot)), second_slot], _NO_RANGES, bundle_count=3, seed=9)

    assert first == second
