"""預算分類 rollup 純函式單元測試（M-02）。"""

import pytest

from app.core.exceptions import BusinessError
from app.features.finance.utils.budget_category import (
    assert_no_overlapping_budget_categories,
    build_budget_category_rollup_ids,
)


@pytest.mark.unit
def test_build_budget_category_rollup_given_parent_with_children_will_expand() -> None:
    child_map = {10: [11, 12]}
    assert build_budget_category_rollup_ids(10, child_map) == [10, 11, 12]


@pytest.mark.unit
def test_build_budget_category_rollup_given_leaf_category_will_stay_single() -> None:
    child_map: dict[int, list[int]] = {10: [11]}
    assert build_budget_category_rollup_ids(20, child_map) == [20]


@pytest.mark.unit
def test_assert_no_overlapping_budget_categories_given_parent_and_child_will_raise() -> None:
    child_map = {10: [11, 12]}
    with pytest.raises(BusinessError, match="同一預算不可同時設定父分類與其子分類"):
        assert_no_overlapping_budget_categories([10, 11], child_map)


@pytest.mark.unit
def test_assert_no_overlapping_budget_categories_given_disjoint_items_will_pass() -> None:
    child_map = {10: [11]}
    assert_no_overlapping_budget_categories([10, 20], child_map)
