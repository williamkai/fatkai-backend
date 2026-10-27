from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from httpx import AsyncClient

from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_budget,
    create_child_account,
    create_finance_api,
    create_goal,
    create_transaction,
    expense_category_id,
    resource_id,
    response_items,
    response_object,
    transfer,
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
class _LoaderSmokeResources:
    transaction: dict[str, Any]
    budget_id: int
    goal: dict[str, Any]


async def test_finance_loader_given_smoke_paths_will_succeed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    resources = await _arrange_loader_smoke_resources(api, category_id)

    _assert_loader_write_response_contract(resources)
    transaction_id = resource_id(resources.transaction)
    goal_id = resource_id(resources.goal)
    await _assert_transaction_loader_contract(api, transaction_id)
    await _assert_budget_loader_contract(api, resources.budget_id)
    await _assert_goal_loader_contract(api, goal_id)
    await _assert_dashboard_loader_contract(api, goal_id)

    missing_binding = await api.post("/goals/", json={"name": "虛擬儲蓄", "target_amount": "3000.00"})
    assert missing_binding.status_code == 422


async def test_monthly_report_given_midnight_first_day_will_not_double_count(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    account_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="500.00",
        transaction_at="2026-07-31T23:59:59+08:00",
    )
    await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="1000.00",
        transaction_at="2026-08-01T00:00:00+08:00",
    )

    july = response_object(await api.get("/reports/monthly", params={"year": 2026, "month": 7}))
    august = response_object(await api.get("/reports/monthly", params={"year": 2026, "month": 8}))

    assert float(july["total_expense"]) == pytest.approx(500.0)
    assert float(august["total_expense"]) == pytest.approx(1000.0)
    assert len(july["expense_breakdown"]) == 1
    assert len(august["expense_breakdown"]) == 1


async def test_dashboard_net_worth_given_parent_children_will_use_family_balance(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="父", initial_balance="7000"))
    child_a_id = resource_id(await create_child_account(api, parent_id=parent_id, name="a1"))
    child_b_id = resource_id(await create_child_account(api, parent_id=parent_id, name="a2"))
    await transfer(api, source_id=parent_id, target_id=child_a_id, amount="3000")
    await transfer(api, source_id=parent_id, target_id=child_b_id, amount="2000")

    dashboard = response_object(await api.get("/dashboard/"))
    parent = next(item for item in dashboard["accounts"] if item["id"] == parent_id)
    child_ids = {item["id"] for item in dashboard["accounts"] if item["parent_id"] == parent_id}

    assert float(dashboard["net_worth"]) == pytest.approx(7000.0)
    assert child_ids == {child_a_id, child_b_id}
    assert float(parent["current_balance"]) == pytest.approx(2000.0)
    assert float(parent["children_balance_sum"]) == pytest.approx(5000.0)
    assert float(parent["family_balance"]) == pytest.approx(7000.0)


async def _arrange_loader_smoke_resources(api: FinanceApi, category_id: int) -> _LoaderSmokeResources:
    account_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    transaction = await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="350.00",
        transaction_at="2026-06-19T12:00:00+00:00",
        merchant="測試商家",
    )
    budget = await create_budget(api, name="六月生活費", category_id=category_id)
    goal = await create_goal(api, account_id=account_id, name="旅遊基金", target_amount="5000.00")
    return _LoaderSmokeResources(transaction=transaction, budget_id=resource_id(budget), goal=goal)


def _assert_loader_write_response_contract(resources: _LoaderSmokeResources) -> None:
    assert resources.transaction["account"]["name"] == "活儲"
    assert resources.transaction["category"]["name"] == "餐飲"
    assert resources.goal["status"] == "completed"
    assert float(resources.goal["current_amount"]) == pytest.approx(9650.0)


async def _assert_transaction_loader_contract(api: FinanceApi, transaction_id: int) -> None:
    detail = response_object(await api.get(f"/transactions/{transaction_id}"))
    items = response_items(await api.get("/transactions/"))
    listed = next(item for item in items if item["id"] == transaction_id)

    assert detail["account"]["name"] == "活儲"
    assert detail["category"]["name"] == "餐飲"
    assert listed["account"]["name"] == "活儲"
    assert listed["category"]["name"] == "餐飲"


async def _assert_budget_loader_contract(api: FinanceApi, budget_id: int) -> None:
    budget = response_object(await api.get(f"/budgets/{budget_id}"))

    assert len(budget["items"]) == 1
    assert budget["items"][0]["category"]["name"] == "餐飲"


async def _assert_goal_loader_contract(api: FinanceApi, goal_id: int) -> None:
    active = response_items(await api.get("/goals/", params={"status": "active"}))
    completed = response_items(await api.get("/goals/", params={"status": "completed"}))
    goal = next(item for item in completed if item["id"] == goal_id)

    assert goal_id not in {item["id"] for item in active}
    assert goal["linked_account"]["name"] == "活儲"
    assert float(goal["current_amount"]) == pytest.approx(9650.0)
    assert goal["status"] == "completed"


async def _assert_dashboard_loader_contract(api: FinanceApi, completed_goal_id: int) -> None:
    dashboard: dict[str, Any] = response_object(await api.get("/dashboard/"))

    assert dashboard["recent_transactions"][0]["account"]["name"] == "活儲"
    assert dashboard["active_budgets"][0]["budget"]["items"][0]["category"]["name"] == "餐飲"
    assert completed_goal_id not in {item["id"] for item in dashboard["active_goals"]}
