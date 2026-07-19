from datetime import date

import pytest
from pydantic import BaseModel, ValidationError

from app.features.finance.schemas.account_schema import AccountUpdate
from app.features.finance.schemas.budget_schema import BudgetUpdate
from app.features.finance.schemas.category_schema import CategoryUpdate
from app.features.finance.schemas.goal_schema import GoalUpdate
from app.features.finance.schemas.transaction_schema import TransactionUpdate


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "field_name"),
    [
        (AccountUpdate, "name"),
        (TransactionUpdate, "amount"),
        (TransactionUpdate, "transaction_at"),
        (TransactionUpdate, "category_id"),
        (CategoryUpdate, "name"),
        (CategoryUpdate, "sort_order"),
        (BudgetUpdate, "name"),
        (BudgetUpdate, "billing_start_day"),
        (BudgetUpdate, "is_active"),
        (GoalUpdate, "name"),
        (GoalUpdate, "target_amount"),
        (GoalUpdate, "linked_account_id"),
        (GoalUpdate, "status"),
    ],
)
def test_patch_schema_given_required_field_is_explicit_null_will_reject(
    schema: type[BaseModel],
    field_name: str,
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate({field_name: None})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "field_name"),
    [
        (AccountUpdate, "note"),
        (AccountUpdate, "credit_card_settings"),
        (TransactionUpdate, "merchant"),
        (TransactionUpdate, "description"),
        (TransactionUpdate, "note"),
        (CategoryUpdate, "icon"),
        (CategoryUpdate, "color"),
        (BudgetUpdate, "total_limit_amount"),
        (GoalUpdate, "target_date"),
        (GoalUpdate, "note"),
    ],
)
def test_patch_schema_given_nullable_field_is_explicit_null_will_preserve_clear(
    schema: type[BaseModel],
    field_name: str,
) -> None:
    parsed = schema.model_validate({field_name: None})

    assert field_name in parsed.model_fields_set
    assert getattr(parsed, field_name) is None


@pytest.mark.unit
@pytest.mark.parametrize(
    "schema",
    [AccountUpdate, TransactionUpdate, CategoryUpdate, BudgetUpdate, GoalUpdate],
)
def test_patch_schema_given_required_fields_are_omitted_will_allow_partial_update(
    schema: type[BaseModel],
) -> None:
    parsed = schema.model_validate({})

    assert parsed.model_fields_set == set()


@pytest.mark.unit
def test_goal_patch_schema_given_nullable_date_will_still_accept_value() -> None:
    parsed = GoalUpdate.model_validate({"target_date": date(2026, 12, 31)})

    assert parsed.target_date == date(2026, 12, 31)
