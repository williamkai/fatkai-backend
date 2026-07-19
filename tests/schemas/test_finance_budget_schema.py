"""Finance Budget request schema 不變量測試。"""

import pytest
from pydantic import ValidationError

from app.features.finance.schemas.budget_schema import BudgetCreate, BudgetUpdate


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
