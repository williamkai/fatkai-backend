"""預算摘要邊界與分類結構規則（R-046、R-047）。"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient

from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_category,
    create_finance_api,
    create_transaction,
    expense_category_id,
    income_category_id,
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


def _money(value: object) -> Decimal:
    return Decimal(str(value))


async def _spend(api: FinanceApi, account: int, category: int, amount: str, day: date) -> None:
    await create_transaction(
        api,
        account_id=account,
        transaction_type="expense",
        amount=amount,
        category_id=category,
        transaction_at=f"{day.isoformat()}T12:00:00+08:00",
    )


async def _create_budget(api: FinanceApi, payload: dict[str, Any]) -> int:
    return resource_id(response_object(await api.post("/budgets/", json=payload)))


async def test_budget_summary_given_spent_below_equal_and_above_limits_will_flag_only_overspend(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-047：分類與總額在低於／等於／高於上限時，只有「高於」判為超支，剩餘額度可為負。"""
    api = await create_finance_api(async_client, api_user_factory)
    account = resource_id(await create_account(api, name="帳戶", initial_balance="10000.00"))
    below, equal, above = [
        resource_id(await create_category(api, name=name, category_type="expense")) for name in ("低於", "等於", "高於")
    ]
    budget = await _create_budget(
        api,
        {
            "name": "邊界預算",
            "period_type": "monthly",
            "billing_start_day": 1,
            "total_limit_amount": "250.00",
            "items": [{"category_id": category, "limit_amount": "100.00"} for category in (below, equal, above)],
        },
    )
    period_start = date.fromisoformat(response_object(await api.get(f"/budgets/{budget}/summary"))["period_start"])
    for category, amount in ((below, "50.00"), (equal, "100.00"), (above, "101.00")):
        await _spend(api, account, category, amount, period_start)

    summary = response_object(await api.get(f"/budgets/{budget}/summary"))

    by_category = {item["category_id"]: item for item in summary["items"]}
    assert [by_category[c]["is_over_budget"] for c in (below, equal, above)] == [False, False, True]
    assert [_money(by_category[c]["remaining_amount"]) for c in (below, equal, above)] == [
        Decimal("50"),
        Decimal("0"),
        Decimal("-1"),
    ]
    assert (_money(summary["total_spent"]), _money(summary["total_remaining"])) == (Decimal("251"), Decimal("-1"))
    assert summary["is_over_total"] is True


async def test_budget_summary_given_yearly_period_will_count_from_period_start_only(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-047：年度預算週期約一年；起始日當天的支出計入，前一天的不計入。"""
    api = await create_finance_api(async_client, api_user_factory)
    account = resource_id(await create_account(api, name="帳戶", initial_balance="10000.00"))
    category = await expense_category_id(api)
    budget = await _create_budget(
        api,
        {
            "name": "年度預算",
            "period_type": "yearly",
            "billing_start_day": 1,
            "items": [{"category_id": category, "limit_amount": "5000.00"}],
        },
    )
    period = response_object(await api.get(f"/budgets/{budget}/summary"))
    period_start = date.fromisoformat(period["period_start"])
    period_end = date.fromisoformat(period["period_end"])
    await _spend(api, account, category, "30.00", period_start)
    await _spend(api, account, category, "70.00", period_start - timedelta(days=1))

    summary = response_object(await api.get(f"/budgets/{budget}/summary"))

    assert 364 <= (period_end - period_start).days <= 366
    assert _money(summary["total_spent"]) == Decimal("30")


async def test_budget_given_income_category_will_reject_create_and_full_replace_without_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-047：預算只能綁定支出分類；建立與全量替換引用收入分類都回 400，既有明細不變。"""
    api = await create_finance_api(async_client, api_user_factory)
    expense = await expense_category_id(api)
    income = await income_category_id(api)
    base = {"period_type": "monthly", "billing_start_day": 1}

    created = await api.post(
        "/budgets/", json={**base, "name": "收入預算", "items": [{"category_id": income, "limit_amount": "1.00"}]}
    )
    budget = await _create_budget(
        api, {**base, "name": "支出預算", "items": [{"category_id": expense, "limit_amount": "1.00"}]}
    )
    replaced = await api.patch(f"/budgets/{budget}", json={"items": [{"category_id": income, "limit_amount": "9.00"}]})

    assert (created.status_code, replaced.status_code) == (400, 400)
    items = response_object(await api.get(f"/budgets/{budget}"))["items"]
    assert [(item["category_id"], _money(item["limit_amount"])) for item in items] == [(expense, Decimal("1"))]
    assert "收入預算" not in {item["name"] for item in response_items(await api.get("/budgets/"))}


async def test_category_given_invalid_structure_or_system_edit_will_reject_and_delete_will_emit_tombstone(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-046：子分類類型須與父層相同、只支援兩層、系統分類不可修改；未使用分類刪除後 sync 回 tombstone。"""
    api = await create_finance_api(async_client, api_user_factory)
    parent = resource_id(await create_category(api, name="父層", category_type="expense"))
    child = resource_id(await create_category(api, name="子層", category_type="expense", parent_id=parent))

    mismatch = await api.post("/categories/", json={"name": "錯類型", "category_type": "income", "parent_id": parent})
    third = await api.post("/categories/", json={"name": "第三層", "category_type": "expense", "parent_id": child})
    system = await api.patch(f"/categories/{await expense_category_id(api)}", json={"name": "改系統分類"})
    deleted = await api.delete(f"/categories/{child}")

    assert (mismatch.status_code, third.status_code, system.status_code) == (400, 400, 403)
    assert deleted.status_code == 200
    tombstones = {item["id"]: item for item in response_items(await api.get("/categories/sync"))}
    assert tombstones[child]["deleted_at"] is not None
