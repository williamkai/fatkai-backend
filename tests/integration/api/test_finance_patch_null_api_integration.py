from __future__ import annotations

from dataclasses import dataclass

import pytest
from httpx import AsyncClient

from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_budget,
    create_category,
    create_finance_api,
    create_goal,
    create_transaction,
    expense_category_id,
    resource_id,
    response_object,
)
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@dataclass(frozen=True, slots=True)
class _PatchResources:
    account_id: int
    transaction_id: int
    category_id: int
    budget_id: int
    goal_id: int


async def test_finance_patch_given_required_field_is_null_will_return_422_without_mutation(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    resources = await _create_patch_resources(api)
    cases = _required_null_cases(resources)

    for path, field_name in cases:
        response = await api.patch(path, json={field_name: None})
        assert response.status_code == 422
        assert response.json()["code"] == "VALIDATION_ERROR"

    await _assert_required_values_unchanged(api, resources)


async def test_finance_patch_given_nullable_field_is_null_will_clear_value(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    resources = await _create_nullable_resources(api)
    cases = [
        (f"/accounts/{resources.account_id}", "note"),
        (f"/transactions/{resources.transaction_id}", "merchant"),
        (f"/categories/{resources.category_id}", "icon"),
        (f"/budgets/{resources.budget_id}", "total_limit_amount"),
        (f"/goals/{resources.goal_id}", "target_date"),
    ]

    for path, field_name in cases:
        updated = response_object(await api.patch(path, json={field_name: None}))
        assert updated[field_name] is None


async def test_budget_patch_given_items_null_or_empty_will_keep_or_clear_items(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-037：items 省略／null 不變更明細，非空陣列全量替換、items=[] 清空，回應與持久狀態一致。"""
    api = await create_finance_api(async_client, api_user_factory)
    category_id = resource_id(await create_category(api, name="明細分類", category_type="expense"))
    other_id = resource_id(await create_category(api, name="替換分類", category_type="expense"))
    budget_id = resource_id(await create_budget(api, name="明細預算", category_id=category_id))

    kept = response_object(await api.patch(f"/budgets/{budget_id}", json={"items": None}))
    assert [item["category_id"] for item in kept["items"]] == [category_id]

    replaced = response_object(
        await api.patch(f"/budgets/{budget_id}", json={"items": [{"category_id": other_id, "limit_amount": "10"}]})
    )
    assert [item["category_id"] for item in replaced["items"]] == [other_id]

    cleared = response_object(await api.patch(f"/budgets/{budget_id}", json={"items": []}))
    assert cleared["items"] == []
    persisted = response_object(await api.get(f"/budgets/{budget_id}"))
    assert persisted["items"] == []


async def _create_patch_resources(api: FinanceApi) -> _PatchResources:
    category_id = resource_id(await create_category(api, name="PATCH分類", category_type="expense"))
    account_id = resource_id(await create_account(api, name="PATCH帳戶", initial_balance="1000"))
    transaction_id = resource_id(
        await create_transaction(
            api,
            account_id=account_id,
            category_id=category_id,
            transaction_type="expense",
            amount="10",
        )
    )
    budget_id = resource_id(await create_budget(api, name="PATCH預算", category_id=category_id))
    goal_id = resource_id(await create_goal(api, account_id=account_id, name="PATCH目標", target_amount="2000"))
    return _PatchResources(account_id, transaction_id, category_id, budget_id, goal_id)


async def _create_nullable_resources(api: FinanceApi) -> _PatchResources:
    system_category_id = await expense_category_id(api)
    category = response_object(
        await api.post(
            "/categories/",
            json={"name": "可清除分類", "category_type": "expense", "icon": "icon"},
        )
    )
    account_id = resource_id(await create_account(api, name="可清除帳戶", initial_balance="1000", note="note"))
    transaction = await create_transaction(
        api,
        account_id=account_id,
        category_id=system_category_id,
        transaction_type="expense",
        amount="10",
        merchant="merchant",
    )
    budget = response_object(
        await api.post(
            "/budgets/",
            json={"name": "可清除預算", "total_limit_amount": "500", "items": []},
        )
    )
    goal = response_object(
        await api.post(
            "/goals/",
            json={
                "name": "可清除目標",
                "target_amount": "2000",
                "linked_account_id": account_id,
                "target_date": "2026-12-31",
            },
        )
    )
    return _PatchResources(
        account_id, resource_id(transaction), resource_id(category), resource_id(budget), resource_id(goal)
    )


def _required_null_cases(resources: _PatchResources) -> list[tuple[str, str]]:
    return [
        (f"/accounts/{resources.account_id}", "name"),
        (f"/transactions/{resources.transaction_id}", "amount"),
        (f"/transactions/{resources.transaction_id}", "transaction_at"),
        (f"/transactions/{resources.transaction_id}", "category_id"),
        (f"/categories/{resources.category_id}", "name"),
        (f"/categories/{resources.category_id}", "sort_order"),
        (f"/budgets/{resources.budget_id}", "name"),
        (f"/budgets/{resources.budget_id}", "billing_start_day"),
        (f"/budgets/{resources.budget_id}", "is_active"),
        (f"/goals/{resources.goal_id}", "name"),
        (f"/goals/{resources.goal_id}", "target_amount"),
        (f"/goals/{resources.goal_id}", "linked_account_id"),
        (f"/goals/{resources.goal_id}", "status"),
    ]


async def _assert_required_values_unchanged(api: FinanceApi, resources: _PatchResources) -> None:
    account = response_object(await api.get(f"/accounts/{resources.account_id}"))
    transaction = response_object(await api.get(f"/transactions/{resources.transaction_id}"))
    category = response_object(await api.get(f"/categories/{resources.category_id}"))
    budget = response_object(await api.get(f"/budgets/{resources.budget_id}"))
    goal = response_object(await api.get(f"/goals/{resources.goal_id}"))

    assert account["name"] == "PATCH帳戶"
    assert float(transaction["amount"]) == pytest.approx(10.0)
    assert transaction["category_id"] == resources.category_id
    assert category["name"] == "PATCH分類" and category["sort_order"] == 0
    assert budget["name"] == "PATCH預算" and budget["billing_start_day"] == 1
    assert budget["is_active"] is True
    assert goal["name"] == "PATCH目標" and float(goal["target_amount"]) == pytest.approx(2000.0)
    assert goal["linked_account_id"] == resources.account_id and goal["status"] == "active"
