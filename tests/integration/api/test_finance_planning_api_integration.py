from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_budget,
    create_category,
    create_finance_api,
    create_transaction,
    expense_category_id,
    resource_id,
    response_items,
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


async def test_budget_summary_given_parent_category_will_include_child_expenses(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_category_id = await expense_category_id(api)
    child_category_id = resource_id(
        await create_category(api, name="早餐", category_type="expense", parent_id=parent_category_id)
    )
    budget_id = resource_id(await create_budget(api, name="生活費", category_id=parent_category_id))
    account_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    await create_transaction(
        api,
        account_id=account_id,
        category_id=child_category_id,
        transaction_type="expense",
        amount="800.00",
        transaction_at="2026-07-08T17:00:00+00:00",
    )

    summary = response_object(await api.get(f"/budgets/{budget_id}/summary"))
    persisted_budget = response_object(await api.get(f"/budgets/{budget_id}"))
    parent_item = next(item for item in summary["items"] if item["category_id"] == parent_category_id)

    assert float(parent_item["spent_amount"]) == pytest.approx(800.0)
    assert parent_item["is_over_budget"] is False
    assert float(summary["total_spent"]) == pytest.approx(800.0)
    assert float(persisted_budget["items"][0]["limit_amount"]) == pytest.approx(5000.0)


async def test_budget_given_parent_and_child_items_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = await expense_category_id(api)
    child_id = resource_id(await create_category(api, name="早餐", category_type="expense", parent_id=parent_id))

    response = await api.post(
        "/budgets/",
        json={
            "name": "重複預算",
            "period_type": "monthly",
            "billing_start_day": 1,
            "items": [
                {"category_id": parent_id, "limit_amount": "5000.00"},
                {"category_id": child_id, "limit_amount": "1000.00"},
            ],
        },
    )

    assert response.status_code == 400
    assert response_items(await api.get("/budgets/")) == []


async def test_create_category_duplicate_root_name_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    first = await create_category(api, name="我的副業", category_type="income")

    second = await api.post("/categories/", json={"name": "我的副業", "category_type": "income"})
    categories = response_items(await api.get("/categories/", params={"category_type": "income", "per_page": 100}))

    assert second.status_code == 409
    assert "同層已存在" in second.json()["message"]
    assert [item["id"] for item in categories if item["name"] == "我的副業"] == [resource_id(first)]


async def test_update_category_rename_duplicate_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    first = await create_category(api, name="分類甲", category_type="expense")
    second = await create_category(api, name="分類乙", category_type="expense")
    second_id = resource_id(second)

    response = await api.patch(f"/categories/{second_id}", json={"name": "分類甲"})
    persisted = response_object(await api.get(f"/categories/{second_id}"))

    assert response.status_code == 409
    assert "同層已存在" in response.json()["message"]
    assert persisted["name"] == "分類乙"
    assert resource_id(first) != second_id


async def test_system_parent_children_given_other_user_child_will_not_leak(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner = await create_finance_api(async_client, api_user_factory)
    other = await create_finance_api(async_client, api_user_factory)
    parent_id = await expense_category_id(owner)
    child = await create_category(owner, name="秘密外食", category_type="expense", parent_id=parent_id)
    child_id = resource_id(child)

    owner_rows = await _expense_categories(owner)
    owner_parent = response_object(await owner.get(f"/categories/{parent_id}"))
    other_rows = await _expense_categories(other)
    other_parent = response_object(await other.get(f"/categories/{parent_id}"))
    owner_rows_after_other_request = await _expense_categories(owner)

    assert "children" not in child
    assert next(item for item in owner_rows if item["id"] == child_id)["parent_id"] == parent_id
    assert all("children" not in item for item in owner_rows)
    assert "children" not in owner_parent
    assert child_id not in {item["id"] for item in other_rows}
    assert "秘密外食" not in {item["name"] for item in other_rows}
    assert "children" not in next(item for item in other_rows if item["id"] == parent_id)
    assert "children" not in other_parent
    assert child_id in {item["id"] for item in owner_rows_after_other_request}


async def _expense_categories(api: FinanceApi) -> list[dict[str, object]]:
    return response_items(await api.get("/categories/", params={"category_type": "expense", "per_page": 100}))
