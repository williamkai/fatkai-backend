"""食物推薦引擎運算保險：節點數上限（確定性）與牆鐘逾時（注入時鐘，不比真實時鐘）。"""

from decimal import Decimal

import pytest

from app.features.nutrition.constants import RECOMMEND_MAX_NODES, RECOMMEND_TIMEOUT_SECONDS
from app.features.nutrition.utils.recommendation_engine import (
    Candidate,
    NutrientValues,
    PruningBundleSolver,
    RangeBounds,
    RangeValues,
    SearchLimits,
    SolverOutcome,
    Truncation,
    build_candidate,
    recommend_template,
    sum_package,
    timeout_result,
)

pytestmark = pytest.mark.unit

_NO_RANGES = RangeValues()
_UNLIMITED = 10**9
_SLOT_SIZE = 8
_FULL_NODES = _SLOT_SIZE + _SLOT_SIZE**2 + _SLOT_SIZE**3  # 3 個 Slot 的食物 id 互不重疊，不剪枝時的展開節點數


class _StepClock:
    """每被讀取一次就前進 1.0 的假時鐘，讓逾時點與節點數一一對應。"""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


def _cand(food_id: int, calories: int) -> Candidate:
    values = NutrientValues(Decimal(calories), Decimal("1"), Decimal("1"), Decimal("1"))
    return build_candidate(food_id, values, Decimal("1"))


def _slots() -> list[list[Candidate]]:
    return [[_cand(slot * 100 + i, 50 + i * 10) for i in range(1, _SLOT_SIZE + 1)] for slot in range(3)]


def _cal_ranges(minimum: str, maximum: str) -> RangeValues:
    return RangeValues(calories=RangeBounds(Decimal(minimum), Decimal(maximum)))


def _solve(limits: SearchLimits | None, ranges: RangeValues = _NO_RANGES) -> SolverOutcome:
    return PruningBundleSolver().enumerate_feasible(_slots(), ranges, limits)


def test_solver_given_no_limits_will_not_truncate_and_expand_all_nodes() -> None:
    outcome = _solve(None)

    assert outcome.truncation is None
    assert outcome.nodes_expanded == _FULL_NODES


def test_solver_given_node_cap_will_stop_exactly_at_cap_and_mark_node_limit() -> None:
    outcome = _solve(SearchLimits(max_nodes=100))

    assert outcome.truncation is Truncation.NODE_LIMIT
    assert outcome.nodes_expanded == 100
    assert 0 < len(outcome.combos) < _SLOT_SIZE**3


def test_solver_given_cap_not_reached_will_not_truncate() -> None:
    outcome = _solve(SearchLimits(max_nodes=_FULL_NODES))

    assert outcome.truncation is None
    assert outcome.nodes_expanded == _FULL_NODES


def test_solver_given_same_input_and_cap_will_truncate_at_same_point_with_same_combos() -> None:
    first = _solve(SearchLimits(max_nodes=137))
    second = _solve(SearchLimits(max_nodes=137))

    assert first == second
    assert first.nodes_expanded == 137


def test_solver_given_node_cap_will_return_only_combos_inside_ranges_and_subset_of_full_result() -> None:
    ranges = _cal_ranges("250", "330")
    full = {tuple(c.food_id for c in combo) for combo in _solve(None, ranges).combos}

    truncated = _solve(SearchLimits(max_nodes=150), ranges)

    found = [tuple(c.food_id for c in combo) for combo in truncated.combos]
    assert truncated.truncation is Truncation.NODE_LIMIT
    assert found
    assert set(found) < full
    for combo in truncated.combos:
        assert Decimal("250") <= sum_package(combo).calories <= Decimal("330")


def test_solver_given_expired_deadline_will_stop_at_clock_tick_and_mark_timeout() -> None:
    clock = _StepClock()

    outcome = _solve(SearchLimits(max_nodes=_UNLIMITED, deadline=100.5, clock=clock))

    assert outcome.truncation is Truncation.TIMEOUT
    assert outcome.nodes_expanded == 100  # 前 100 次讀鐘（1..100）未逾時，第 101 次（101 >= 100.5）停止
    assert outcome.combos


def test_solver_given_both_limits_hit_will_report_node_limit_first() -> None:
    clock = _StepClock()

    outcome = _solve(SearchLimits(max_nodes=50, deadline=50.5, clock=clock))

    assert outcome.truncation is Truncation.NODE_LIMIT
    assert outcome.nodes_expanded == 50


def test_template_given_node_cap_will_warn_truncation_and_keep_bundles_inside_ranges() -> None:
    ranges = _cal_ranges("250", "330")

    result = recommend_template(_slots(), ranges, bundle_count=3, seed=1, limits=SearchLimits(max_nodes=150))

    assert result.truncation is Truncation.NODE_LIMIT
    assert result.nodes_expanded == 150
    assert any("截斷" in w for w in result.warnings)
    assert result.bundles
    by_id = {c.food_id: c for slot in _slots() for c in slot}
    for bundle in result.bundles:
        assert Decimal("250") <= sum_package([by_id[i] for i in bundle]).calories <= Decimal("330")


def test_template_given_same_seed_and_cap_will_return_same_result() -> None:
    limits = SearchLimits(max_nodes=150)

    first = recommend_template(_slots(), _cal_ranges("250", "330"), 3, 7, limits=limits)
    second = recommend_template(_slots(), _cal_ranges("250", "330"), 3, 7, limits=limits)

    assert first == second


def test_template_given_truncated_before_any_combo_will_return_empty_with_truncation_warning_only() -> None:
    result = recommend_template(_slots(), _NO_RANGES, 3, 1, limits=SearchLimits(max_nodes=2))

    assert result.bundles == ()
    assert result.truncation is Truncation.NODE_LIMIT
    assert len(result.warnings) == 1
    assert "截斷" in result.warnings[0]


def test_template_given_timeout_will_warn_timeout_with_found_bundles() -> None:
    limits = SearchLimits(max_nodes=_UNLIMITED, deadline=100.5, clock=_StepClock())

    result = recommend_template(_slots(), _NO_RANGES, 3, 1, limits=limits)

    assert result.truncation is Truncation.TIMEOUT
    assert result.bundles
    assert any("逾時" in w for w in result.warnings)


def test_template_given_no_truncation_will_have_no_truncation_warning() -> None:
    result = recommend_template(_slots(), _NO_RANGES, 3, 1, limits=SearchLimits(max_nodes=_UNLIMITED))

    assert result.truncation is None
    assert not any("截斷" in w for w in result.warnings)


class _StubSolver:
    """窮舉本身不逾時，但結束時把時鐘撥到 deadline 之後，模擬逾時發生在評分階段之前。"""

    def __init__(self, clock: _StepClock, combos: tuple[tuple[Candidate, ...], ...]) -> None:
        self.clock = clock
        self.combos = combos
        self.calls = 0

    def enumerate_feasible(
        self, slots: object, ranges: RangeValues, limits: SearchLimits | None = None
    ) -> SolverOutcome:
        self.calls += 1
        self.clock.now = 1_000.0
        return SolverOutcome(combos=self.combos, nodes_expanded=7)


def test_template_given_deadline_passed_after_search_will_still_mark_timeout_and_keep_valid_bundles() -> None:
    clock = _StepClock()
    slots = _slots()
    combos = tuple((a, b, c) for a in slots[0][:2] for b in slots[1][:2] for c in slots[2][:2])
    solver = _StubSolver(clock, combos)
    limits = SearchLimits(max_nodes=_UNLIMITED, deadline=50.0, clock=clock)

    result = recommend_template(slots, _NO_RANGES, 3, 1, solver=solver, limits=limits)

    assert solver.calls == 1
    assert result.truncation is Truncation.TIMEOUT
    assert any("逾時" in w for w in result.warnings)
    assert result.bundles
    allowed = {tuple(c.food_id for c in combo) for combo in combos}
    assert set(result.bundles) <= allowed


def test_template_given_deadline_passed_between_slot_preparation_will_stop_before_search() -> None:
    clock = _StepClock()
    solver = _StubSolver(clock, ())
    limits = SearchLimits(max_nodes=_UNLIMITED, deadline=2.5, clock=clock)  # 進入(1)、Slot 2(2)通過，Slot 3(3)逾時

    result = recommend_template(_slots(), _NO_RANGES, 3, 1, solver=solver, limits=limits)

    assert solver.calls == 0
    assert result.bundles == ()
    assert result.truncation is Truncation.TIMEOUT
    assert any("逾時" in w for w in result.warnings)


def test_template_given_deadline_already_passed_at_entry_will_return_timeout_without_work() -> None:
    clock = _StepClock()
    solver = _StubSolver(clock, ())
    limits = SearchLimits(max_nodes=_UNLIMITED, deadline=0.5, clock=clock)

    result = recommend_template(_slots(), _NO_RANGES, 3, 1, solver=solver, limits=limits)

    assert solver.calls == 0
    assert result == timeout_result()


def test_template_given_single_slot_and_deadline_passed_will_return_timeout() -> None:
    limits = SearchLimits(max_nodes=_UNLIMITED, deadline=0.5, clock=_StepClock())

    result = recommend_template(_slots()[:1], _NO_RANGES, 3, 1, limits=limits)

    assert result.bundles == ()
    assert result.truncation is Truncation.TIMEOUT


def test_safety_constants_given_defaults_will_be_positive_tentative_values() -> None:
    assert RECOMMEND_MAX_NODES > 0
    assert RECOMMEND_TIMEOUT_SECONDS == 5
