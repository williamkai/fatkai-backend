"""基準腳本資料產生器單元測試：只驗證形狀與確定性，不比較時間。"""

import pytest

from scripts.bench_food_recommendation import build_scenarios, generate_foods


@pytest.mark.unit
def test_generate_foods_given_same_seed_will_be_deterministic() -> None:
    first = generate_foods(60, seed=7)
    second = generate_foods(60, seed=7)
    assert first == second
    assert first != generate_foods(60, seed=8)


@pytest.mark.unit
def test_generate_foods_given_count_will_have_sequential_ids_and_multiple_categories() -> None:
    foods = generate_foods(400, seed=1)
    assert [f.candidate.food_id for f in foods] == list(range(1, 401))
    assert len({f.category_id for f in foods}) >= 3
    assert all(f.candidate.package.calories >= 0 and f.candidate.package.protein >= 0 for f in foods)


@pytest.mark.unit
def test_build_scenarios_given_defaults_will_cover_required_shapes() -> None:
    scenarios = {s.key: s for s in build_scenarios()}
    assert {"typical", "single_slot", "worst_shape", "tight", "loose"} <= scenarios.keys()
    assert len(scenarios["typical"].templates) == 1
    assert len(scenarios["typical"].templates[0]) == 3
    assert len(scenarios["single_slot"].templates[0]) == 1
    assert [len(t) for t in scenarios["worst_shape"].templates] == [3, 3, 3]
