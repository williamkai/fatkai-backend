from decimal import Decimal

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.features.finance.constants import FINANCE_AMOUNT_MAX
from app.features.finance.schemas._decimal_types import FinanceAmount
from app.features.finance.schemas.account_schema import AccountCreate, AccountPartition
from app.features.finance.schemas.budget_schema import BudgetCreate, BudgetUpdate
from app.features.finance.schemas.goal_schema import GoalCreate, GoalUpdate
from app.features.finance.schemas.transaction_schema import TransactionCreate, TransactionUpdate


@pytest.mark.unit
def test_finance_amount_given_roundable_precision_and_exact_capacity_will_normalize_and_accept() -> None:
    adapter = TypeAdapter(FinanceAmount)

    assert adapter.validate_python("1.235") == Decimal("1.24")
    assert adapter.validate_python(str(FINANCE_AMOUNT_MAX)) == FINANCE_AMOUNT_MAX


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "payload"),
    [
        (AccountCreate, {"name": "超界帳戶", "account_type": "cash", "initial_balance": "1000000000000"}),
        (AccountPartition, {"name": "超界子帳", "allocate_amount": "1000000000000"}),
        (
            TransactionCreate,
            {
                "account_id": 1,
                "transaction_type": "adjustment_add",
                "amount": "1000000000000",
                "transaction_at": "2026-07-18T00:00:00Z",
            },
        ),
        (TransactionUpdate, {"amount": "1000000000000"}),
        (BudgetCreate, {"name": "超界預算", "total_limit_amount": "1000000000000"}),
        (BudgetUpdate, {"items": [{"category_id": 1, "limit_amount": "1000000000000"}]}),
        (GoalCreate, {"name": "超界目標", "target_amount": "1000000000000", "linked_account_id": 1}),
        (GoalUpdate, {"target_amount": "1000000000000"}),
    ],
)
def test_finance_write_schema_given_value_beyond_numeric_capacity_will_reject(
    schema: type[BaseModel],
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="金額超出可儲存範圍"):
        schema.model_validate(payload)
