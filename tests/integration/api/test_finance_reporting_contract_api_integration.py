"""Finance Dashboard／Reports 的授權、隔離與數值契約（R-053、R-054）。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.utils.date_utils import TPE_TZ
from tests.integration.api.finance_test_support import (
    FINANCE_BASE,
    create_account,
    create_category,
    create_finance_api,
    create_goal,
    create_transaction,
    expense_category_id,
    income_category_id,
    resource_id,
    response_object,
)
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_DASHBOARD_NOW = "app.features.finance.use_cases.finance_dashboard_use_case.now_tpe"
_REPORT_NOW = "app.features.finance.use_cases.finance_report_use_case.now_tpe"
_READ_PATHS = ("/dashboard/", "/reports/monthly?year=2026&month=3", "/reports/trend")


async def test_finance_reports_given_user_without_finance_module_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-053：Dashboard／月報／趨勢都在 FINANCE router guard 後。"""
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))

    for path in _READ_PATHS:
        response = await async_client.get(FINANCE_BASE + path, headers=headers)
        assert response.status_code == 403, path
        assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_finance_reports_given_other_user_data_will_not_include_it(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-053：另一位 User 的 Account、Goal 與 Transaction 不會進入自己的 aggregate。"""
    fixed_now = datetime(2026, 3, 15, 12, tzinfo=TPE_TZ)
    monkeypatch.setattr(_DASHBOARD_NOW, lambda: fixed_now)
    monkeypatch.setattr(_REPORT_NOW, lambda: fixed_now)
    owner = await create_finance_api(async_client, api_user_factory)
    viewer = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(owner, name="他人帳戶", initial_balance="9000"))
    await create_goal(owner, account_id=account_id, name="他人目標", target_amount="100000")
    await create_transaction(
        owner,
        account_id=account_id,
        category_id=await expense_category_id(owner),
        transaction_type="expense",
        amount="400",
        transaction_at="2026-03-10T12:00:00+08:00",
    )

    dashboard = response_object(await viewer.get("/dashboard/"))
    monthly = response_object(await viewer.get("/reports/monthly", params={"year": 2026, "month": 3}))
    trend = response_object(await viewer.get("/reports/trend", params={"months": 1}))

    assert _money(dashboard["net_worth"]) == 0
    assert dashboard["accounts"] == [] and dashboard["active_goals"] == []
    assert dashboard["recent_transactions"] == []
    assert _money(dashboard["monthly_expense"]) == 0
    assert _money(monthly["total_expense"]) == 0 and monthly["expense_breakdown"] == []
    assert [_money(item["expense"]) for item in trend["months"]] == [Decimal("0")]


async def test_dashboard_given_liability_and_month_boundary_will_subtract_debt_and_count_current_month(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-054：Liability 以負值計入淨值；本月以台北曆月半開區間計算收支。"""
    monkeypatch.setattr(_DASHBOARD_NOW, lambda: datetime(2026, 8, 15, 12, tzinfo=TPE_TZ))
    api = await create_finance_api(async_client, api_user_factory)
    await create_account(api, name="房貸", account_type="loan", initial_balance="1200")
    bank_id = resource_id(await create_account(api, name="活儲", initial_balance="5000"))
    expense_id = await expense_category_id(api)
    income_id = await income_category_id(api)
    for amount, tx_type, category_id, at in (
        ("500", "expense", expense_id, "2026-07-31T23:59:59+08:00"),
        ("1000", "expense", expense_id, "2026-08-01T00:00:00+08:00"),
        ("2000", "income", income_id, "2026-08-31T23:59:59+08:00"),
        ("999", "income", income_id, "2026-09-01T00:00:00+08:00"),
    ):
        await create_transaction(
            api,
            account_id=bank_id,
            category_id=category_id,
            transaction_type=tx_type,
            amount=amount,
            transaction_at=at,
        )

    dashboard = response_object(await api.get("/dashboard/"))

    # 活儲 5000 - 500 - 1000 + 2000 + 999 = 6499；扣掉房貸 1200
    assert _money(dashboard["net_worth"]) == Decimal("5299")
    assert _money(dashboard["monthly_expense"]) == Decimal("1000")
    assert _money(dashboard["monthly_income"]) == Decimal("2000")
    assert _money(dashboard["monthly_balance"]) == Decimal("1000")


async def test_monthly_report_given_income_and_expenses_will_return_totals_and_breakdown(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-054：月報的收支總計、結餘與各分類 breakdown 的 ID／名稱／金額／佔比。"""
    api = await create_finance_api(async_client, api_user_factory)
    bank_id = resource_id(await create_account(api, name="活儲", initial_balance="10000"))
    food_id = await expense_category_id(api)
    custom_id = resource_id(await create_category(api, name="報表自訂支出", category_type="expense"))
    salary_id = await income_category_id(api)
    for amount, tx_type, category_id in (("750", "expense", food_id), ("250", "expense", custom_id)):
        await create_transaction(
            api,
            account_id=bank_id,
            category_id=category_id,
            transaction_type=tx_type,
            amount=amount,
            transaction_at="2026-03-10T12:00:00+08:00",
        )
    await create_transaction(
        api,
        account_id=bank_id,
        category_id=salary_id,
        transaction_type="income",
        amount="3000",
        transaction_at="2026-03-05T12:00:00+08:00",
    )

    report = response_object(await api.get("/reports/monthly", params={"year": 2026, "month": 3}))

    assert (_money(report["total_income"]), _money(report["total_expense"])) == (Decimal("3000"), Decimal("1000"))
    assert _money(report["balance"]) == Decimal("2000")
    expense = {item["category_id"]: item for item in report["expense_breakdown"]}
    assert set(expense) == {food_id, custom_id}
    assert (expense[food_id]["category_name"], expense[custom_id]["category_name"]) == ("餐飲", "報表自訂支出")
    assert (_money(expense[food_id]["amount"]), expense[food_id]["percentage"]) == (Decimal("750"), 75.0)
    assert (_money(expense[custom_id]["amount"]), expense[custom_id]["percentage"]) == (Decimal("250"), 25.0)
    [income] = report["income_breakdown"]
    assert (income["category_id"], income["category_name"], income["percentage"]) == (salary_id, "薪資收入", 100.0)


async def test_trend_report_given_month_counts_will_zero_fill_and_cross_year(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-054：預設 6 個月、1／24 邊界、0／25 回 422、空月份補零與跨年推進。"""
    monkeypatch.setattr(_REPORT_NOW, lambda: datetime(2026, 2, 15, 12, tzinfo=TPE_TZ))
    api = await create_finance_api(async_client, api_user_factory)
    bank_id = resource_id(await create_account(api, name="活儲", initial_balance="10000"))
    for amount, tx_type, category_id, at in (
        ("300", "expense", await expense_category_id(api), "2025-12-10T12:00:00+08:00"),
        ("800", "income", await income_category_id(api), "2026-02-05T12:00:00+08:00"),
    ):
        await create_transaction(
            api, account_id=bank_id, category_id=category_id, transaction_type=tx_type, amount=amount, transaction_at=at
        )

    three = response_object(await api.get("/reports/trend", params={"months": 3}))["months"]
    default = response_object(await api.get("/reports/trend"))["months"]
    one = response_object(await api.get("/reports/trend", params={"months": 1}))["months"]
    max_months = response_object(await api.get("/reports/trend", params={"months": 24}))["months"]

    assert [(m["year"], m["month"]) for m in three] == [(2025, 12), (2026, 1), (2026, 2)]
    assert [(_money(m["income"]), _money(m["expense"]), _money(m["balance"])) for m in three] == [
        (Decimal("0"), Decimal("300"), Decimal("-300")),
        (Decimal("0"), Decimal("0"), Decimal("0")),
        (Decimal("800"), Decimal("0"), Decimal("800")),
    ]
    assert len(default) == 6 and (default[0]["year"], default[0]["month"]) == (2025, 9)
    assert [(m["year"], m["month"]) for m in one] == [(2026, 2)]
    assert len(max_months) == 24 and (max_months[0]["year"], max_months[0]["month"]) == (2024, 3)
    for invalid in (0, 25):
        assert (await api.get("/reports/trend", params={"months": invalid})).status_code == 422


def _money(value: object) -> Decimal:
    return Decimal(str(value))
