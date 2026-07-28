"""Finance Budget request schema 不變量測試。"""

import pytest
from pydantic import ValidationError

from app.features.finance.schemas.budget_schema import BudgetCreate, BudgetUpdate
from app.shared.constants import FINANCE_BUDGET_ITEMS_MAX


def _items(count: int) -> list[dict[str, object]]:
    return [{"category_id": i, "limit_amount": "10.00"} for i in range(1, count + 1)]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "payload"),
    [
        (
            BudgetCreate,
            {
                "name": "重複預算",
                "items": [
                    {"category_id": 7, "limit_amount": "100"},
                    {"category_id": 7, "limit_amount": "200"},
                ],
            },
        ),
        (
            BudgetUpdate,
            {
                "items": [
                    {"category_id": 7, "limit_amount": "100"},
                    {"category_id": 7, "limit_amount": "200"},
                ]
            },
        ),
    ],
)
def test_budget_schema_given_duplicate_item_categories_will_reject(
    schema: type[BudgetCreate] | type[BudgetUpdate],
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="同一預算不可重複設定相同分類"):
        schema.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize("schema", [BudgetCreate, BudgetUpdate])
def test_budget_schema_given_distinct_item_categories_will_accept(
    schema: type[BudgetCreate] | type[BudgetUpdate],
) -> None:
    payload: dict[str, object] = {
        "items": [
            {"category_id": 7, "limit_amount": "100"},
            {"category_id": 8, "limit_amount": "200"},
        ]
    }
    if schema is BudgetCreate:
        payload["name"] = "分類預算"

    result = schema.model_validate(payload)

    assert result.items is not None
    assert [item.category_id for item in result.items] == [7, 8]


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
