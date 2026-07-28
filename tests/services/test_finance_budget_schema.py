"""Budget schema 驗證單元測試（L-SP3-01 items 上限）。"""

import pytest
from pydantic import ValidationError

from app.features.finance.schemas.budget_schema import BudgetCreate, BudgetUpdate
from app.shared.constants import FINANCE_BUDGET_ITEMS_MAX


def _items(count: int) -> list[dict[str, object]]:
    return [{"category_id": i, "limit_amount": "10.00"} for i in range(1, count + 1)]


@pytest.mark.unit
def test_budget_create_given_over_max_items_will_raise_validation_error() -> None:
    """BudgetCreate：items 超過上限應於 schema 層 422。"""
    with pytest.raises(ValidationError):
        BudgetCreate.model_validate({"name": "測試預算", "items": _items(FINANCE_BUDGET_ITEMS_MAX + 1)})


@pytest.mark.unit
def test_budget_create_given_max_items_will_succeed() -> None:
    """BudgetCreate：恰好上限筆數應通過驗證。"""
    budget = BudgetCreate.model_validate({"name": "測試預算", "items": _items(FINANCE_BUDGET_ITEMS_MAX)})
    assert len(budget.items) == FINANCE_BUDGET_ITEMS_MAX


@pytest.mark.unit
def test_budget_update_given_over_max_items_will_raise_validation_error() -> None:
    """BudgetUpdate：items 超過上限應於 schema 層 422。"""
    with pytest.raises(ValidationError):
        BudgetUpdate.model_validate({"items": _items(FINANCE_BUDGET_ITEMS_MAX + 1)})
