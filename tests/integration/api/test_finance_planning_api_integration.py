from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.features.finance.models import FinanceBudget
from app.utils.date_utils import TPE_TZ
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
from tests.support.integration_database import AsyncSessionFactory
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
    current_period = response_object(await api.get(f"/budgets/{budget_id}/summary"))
    period_start = date.fromisoformat(str(current_period["period_start"]))
    transaction_at = datetime.combine(period_start, time(hour=12), tzinfo=TPE_TZ).isoformat()
    await create_transaction(
        api,
        account_id=account_id,
        category_id=child_category_id,
        transaction_type="expense",
        amount="800.00",
        transaction_at=transaction_at,
    )

    summary = response_object(await api.get(f"/budgets/{budget_id}/summary"))
    persisted_budget = response_object(await api.get(f"/budgets/{budget_id}"))
    parent_item = next(item for item in summary["items"] if item["category_id"] == parent_category_id)

    assert float(parent_item["spent_amount"]) == pytest.approx(800.0)
    assert parent_item["is_over_budget"] is False
    assert float(summary["total_spent"]) == pytest.approx(800.0)
    assert float(persisted_budget["items"][0]["limit_amount"]) == pytest.approx(5000.0)


async def test_budget_summaries_given_period_boundary_will_use_half_open_interval(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    budget_id = resource_id(await create_budget(api, name="邊界預算", category_id=category_id))
    account_id = resource_id(await create_account(api, name="邊界帳戶", initial_balance="2000.00"))
    initial_summary = response_object(await api.get(f"/budgets/{budget_id}/summary"))
    period_end = date.fromisoformat(str(initial_summary["period_end"]))
    last_instant = datetime.combine(period_end, time.max, tzinfo=TPE_TZ)
    next_midnight = datetime.combine(period_end + timedelta(days=1), time.min, tzinfo=TPE_TZ)
    await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="100.00",
        transaction_at=last_instant.isoformat(),
    )
    await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="900.00",
        transaction_at=next_midnight.isoformat(),
    )

    single = response_object(await api.get(f"/budgets/{budget_id}/summary"))
    summaries = (await api.get("/budgets/summaries")).json()["data"]
    all_summary = next(item for item in summaries if item["budget"]["id"] == budget_id)
    dashboard = response_object(await api.get("/dashboard/"))
    dashboard_summary = next(item for item in dashboard["active_budgets"] if item["budget"]["id"] == budget_id)

    assert [float(item["total_spent"]) for item in (single, all_summary, dashboard_summary)] == [100.0] * 3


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


async def test_budget_create_given_duplicate_item_categories_will_reject_before_write(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    response = await api.post(
        "/budgets/",
        json={
            "name": "重複分類預算",
            "items": [
                {"category_id": category_id, "limit_amount": "100.00"},
                {"category_id": category_id, "limit_amount": "200.00"},
            ],
        },
    )

    assert response.status_code == 422
    assert "同一預算不可重複設定相同分類" in response.json()["message"]
    assert response_items(await api.get("/budgets/")) == []


async def test_budget_update_given_duplicate_item_categories_will_preserve_original_items(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    budget_id = resource_id(await create_budget(api, name="原始預算", category_id=category_id))
    response = await api.patch(
        f"/budgets/{budget_id}",
        json={
            "name": "不應寫入的名稱",
            "items": [
                {"category_id": category_id, "limit_amount": "100.00"},
                {"category_id": category_id, "limit_amount": "200.00"},
            ],
        },
    )
    persisted = response_object(await api.get(f"/budgets/{budget_id}"))

    assert response.status_code == 422
    assert "同一預算不可重複設定相同分類" in response.json()["message"]
    assert persisted["name"] == "原始預算"
    assert [(item["category_id"], float(item["limit_amount"])) for item in persisted["items"]] == [
        (category_id, 5000.0)
    ]


async def test_budget_update_given_period_type_will_enforce_billing_start_range(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    yearly = response_object(
        await api.post(
            "/budgets/",
            json={
                "name": "年度預算",
                "period_type": "yearly",
                "billing_start_day": 1,
                "items": [{"category_id": category_id, "limit_amount": "5000.00"}],
            },
        )
    )
    valid = await api.patch(f"/budgets/{yearly['id']}", json={"billing_start_day": 12})
    invalid_13 = await api.patch(
        f"/budgets/{yearly['id']}",
        json={"name": "不應寫入", "billing_start_day": 13},
    )
    invalid_31 = await api.patch(f"/budgets/{yearly['id']}", json={"billing_start_day": 31})
    persisted_yearly = response_object(await api.get(f"/budgets/{yearly['id']}"))
    monthly_id = resource_id(await create_budget(api, name="月預算", category_id=category_id))
    monthly = response_object(await api.patch(f"/budgets/{monthly_id}", json={"billing_start_day": 31}))

    assert valid.status_code == 200
    assert invalid_13.status_code == invalid_31.status_code == 400
    assert persisted_yearly["name"] == "年度預算" and persisted_yearly["billing_start_day"] == 12
    assert monthly["billing_start_day"] == 31


async def test_budget_storage_given_invalid_yearly_billing_month_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    yearly = response_object(
        await api.post(
            "/budgets/",
            json={
                "name": "DB年度預算",
                "period_type": "yearly",
                "billing_start_day": 12,
                "items": [{"category_id": category_id, "limit_amount": "100.00"}],
            },
        )
    )

    async with transactional_session_factory() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                update(FinanceBudget).where(FinanceBudget.id == yearly["id"]).values(billing_start_day=13)
            )

    persisted = response_object(await api.get(f"/budgets/{yearly['id']}"))
    assert persisted["billing_start_day"] == 12


async def test_budget_update_given_full_replace_will_persist_exact_items(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = await expense_category_id(api)
    child_id = resource_id(await create_category(api, name="午餐", category_type="expense", parent_id=parent_id))
    budget_id = resource_id(await create_budget(api, name="生活費", category_id=parent_id))

    response = await api.patch(
        f"/budgets/{budget_id}",
        json={"items": [{"category_id": child_id, "limit_amount": "1200.00"}]},
    )
    persisted = response_object(await api.get(f"/budgets/{budget_id}"))

    assert response.status_code == 200
    assert [(item["category_id"], float(item["limit_amount"])) for item in persisted["items"]] == [(child_id, 1200.0)]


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


async def test_list_categories_given_invalid_category_type_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """M-SP2-B03-05：打錯字的category_type必須回422，而非讓DB默默回空集合。"""
    api = await create_finance_api(async_client, api_user_factory)
    await create_category(api, name="我的副業", category_type="income")

    response = await api.get("/categories/", params={"category_type": "incom"})

    assert response.status_code == 422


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


async def test_delete_category_given_unused_custom_leaf_will_soft_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = resource_id(await create_category(api, name="可刪分類", category_type="expense"))

    response = await api.delete(f"/categories/{category_id}")

    assert response.status_code == 200
    assert response.json()["data"] is True
    assert (await api.get(f"/categories/{category_id}")).status_code == 404


async def test_delete_category_given_child_will_conflict_and_preserve_hierarchy(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_category(api, name="父分類", category_type="expense"))
    child_id = resource_id(await create_category(api, name="子分類", category_type="expense", parent_id=parent_id))

    response = await api.delete(f"/categories/{parent_id}")
    parent = response_object(await api.get(f"/categories/{parent_id}"))
    child = response_object(await api.get(f"/categories/{child_id}"))

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    assert parent["id"] == parent_id
    assert child["parent_id"] == parent_id


async def test_delete_category_given_transaction_reference_will_conflict_and_preserve_rows(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = resource_id(await create_category(api, name="交易分類", category_type="expense"))
    account_id = resource_id(await create_account(api, name="交易帳戶", initial_balance="1000.00"))
    transaction = await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="100.00",
    )

    response = await api.delete(f"/categories/{category_id}")
    persisted_tx = response_object(await api.get(f"/transactions/{transaction['id']}"))

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    assert (await api.get(f"/categories/{category_id}")).status_code == 200
    assert persisted_tx["category_id"] == category_id


async def test_delete_category_given_only_referencing_transaction_was_soft_deleted_will_succeed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """回歸測試：has_delete_references() 曾經沒有排除已軟刪除的交易，導致刪光引用某分類的交易後，
    分類仍被誤判成「still referenced」永遠刪不掉。"""
    api = await create_finance_api(async_client, api_user_factory)
    category_id = resource_id(await create_category(api, name="交易分類", category_type="expense"))
    account_id = resource_id(await create_account(api, name="交易帳戶", initial_balance="1000.00"))
    transaction = await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="100.00",
    )

    delete_tx_response = await api.delete(f"/transactions/{transaction['id']}")
    delete_category_response = await api.delete(f"/categories/{category_id}")

    assert delete_tx_response.status_code == 200
    assert delete_category_response.status_code == 200
    assert delete_category_response.json()["data"] is True
    assert (await api.get(f"/categories/{category_id}")).status_code == 404


async def test_delete_category_given_budget_item_reference_will_conflict_and_preserve_rows(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = resource_id(await create_category(api, name="預算分類", category_type="expense"))
    budget_id = resource_id(await create_budget(api, name="保留預算", category_id=category_id))

    response = await api.delete(f"/categories/{category_id}")
    budget = response_object(await api.get(f"/budgets/{budget_id}"))

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    assert (await api.get(f"/categories/{category_id}")).status_code == 200
    assert [item["category_id"] for item in budget["items"]] == [category_id]


async def test_delete_category_given_legal_same_name_hierarchy_will_conflict_without_db_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    root_foo_id = resource_id(await create_category(api, name="Foo", category_type="expense"))
    parent_id = resource_id(await create_category(api, name="P", category_type="expense"))
    child_foo_id = resource_id(await create_category(api, name="Foo", category_type="expense", parent_id=parent_id))

    response = await api.delete(f"/categories/{parent_id}")
    categories = {item["id"]: item for item in await _expense_categories(api)}

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    assert {root_foo_id, parent_id, child_foo_id}.issubset(categories)
    assert categories[child_foo_id]["parent_id"] == parent_id


async def test_delete_category_given_system_category_will_remain_forbidden(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)

    response = await api.delete(f"/categories/{category_id}")

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"
    assert (await api.get(f"/categories/{category_id}")).status_code == 200


async def _expense_categories(api: FinanceApi) -> list[dict[str, object]]:
    return response_items(await api.get("/categories/", params={"category_type": "expense", "per_page": 100}))
