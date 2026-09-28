"""
Finance 寫入原子性：在已 flush 的步驟後注入失敗，公開 API
讀回的狀態必須完整回滾（R-030、R-035、R-039、R-048、R-051）。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.exceptions import DatabaseError
from app.features.finance.repositories import FinanceBudgetRepository, FinanceCategoryRepository, FinanceGoalRepository
from app.features.finance.services import (
    FinanceAccountService,
    FinanceBudgetService,
    FinanceGoalService,
    FinanceTransactionService,
)
from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_budget,
    create_category,
    create_finance_api,
    create_goal,
    create_transaction,
    expense_category_id,
    get_account,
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


def _fail_after(monkeypatch: pytest.MonkeyPatch, owner: type, name: str) -> None:
    """先執行原方法（寫入已 flush），再拋出與 flush 失敗相同型別的 DatabaseError。"""
    original: Callable[..., Awaitable[Any]] = getattr(owner, name)

    async def failing(*args: Any, **kwargs: Any) -> Any:
        await original(*args, **kwargs)
        raise DatabaseError(message="injected")

    monkeypatch.setattr(owner, name, failing)


def _money(value: object) -> Decimal:
    return Decimal(str(value))


async def _balance(api: FinanceApi, account_id: int) -> Decimal:
    return _money((await get_account(api, account_id))["current_balance"])


async def _tx_ids(api: FinanceApi) -> set[int]:
    return {item["id"] for item in response_items(await api.get("/transactions/"))}


@pytest.mark.parametrize(
    ("owner", "name"),
    [
        (FinanceAccountService, "_create_account_uncommitted"),
        (FinanceTransactionService, "_create_transaction_uncommitted"),
    ],
)
async def test_partition_given_failure_after_flush_will_leave_no_child_or_transfer(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
    owner: type,
    name: str,
) -> None:
    """R-030：子帳已 flush、或 Transfer 與餘額已 flush 後失敗，都不留下子帳與交易，母帳餘額不變。"""
    api = await create_finance_api(async_client, api_user_factory)
    parent = resource_id(await create_account(api, name="母帳", initial_balance="1000.00"))
    _fail_after(monkeypatch, owner, name)

    response = await api.post(f"/accounts/{parent}/partition", json={"name": "子帳", "allocate_amount": "300.00"})

    assert response.status_code == 500
    assert [item["name"] for item in response_items(await api.get("/accounts/"))] == ["母帳"]
    assert await _balance(api, parent) == Decimal("1000")
    assert await _tx_ids(api) == set()


async def test_close_given_failure_after_soft_delete_will_restore_transfer_goal_and_account(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-035：轉出、Goal 軟刪除、Account 軟刪除都已 flush 後失敗，全部回滾。"""
    api = await create_finance_api(async_client, api_user_factory)
    closing = resource_id(await create_account(api, name="待封存", initial_balance="500.00"))
    target = resource_id(await create_account(api, name="轉入", initial_balance="0.00"))
    goal = resource_id(await create_goal(api, account_id=closing, name="目標", target_amount="900.00"))
    _fail_after(monkeypatch, FinanceAccountService, "_soft_delete_account_uncommitted")

    response = await api.post(f"/accounts/{closing}/close", json={"transfer_to_account_id": target})

    assert response.status_code == 500
    assert (await _balance(api, closing), await _balance(api, target)) == (Decimal("500"), Decimal("0"))
    assert response_object(await api.get(f"/goals/{goal}"))["status"] == "active"
    assert await _tx_ids(api) == set()


async def test_transaction_writes_given_failure_after_goal_sync_will_roll_back_each_write(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-039：create／PATCH／DELETE 在交易、餘額與 Goal 都已 flush 後失敗，三者都回到寫入前。"""
    api = await create_finance_api(async_client, api_user_factory)
    account = resource_id(await create_account(api, name="帳戶", initial_balance="1000.00"))
    goal = resource_id(await create_goal(api, account_id=account, name="目標", target_amount="5000.00"))
    category = await expense_category_id(api)
    existing = resource_id(
        await create_transaction(
            api, account_id=account, transaction_type="expense", amount="100.00", category_id=category
        )
    )
    _fail_after(monkeypatch, FinanceTransactionService, "_sync_linked_goal_status")

    created = await api.post(
        "/transactions/",
        json={
            "account_id": account,
            "transaction_type": "expense",
            "amount": "50.00",
            "transaction_at": "2026-07-08T12:00:00+00:00",
            "category_id": category,
        },
    )
    patched = await api.patch(f"/transactions/{existing}", json={"amount": "300.00"})
    deleted = await api.delete(f"/transactions/{existing}")

    assert (created.status_code, patched.status_code, deleted.status_code) == (500, 500, 500)
    assert await _tx_ids(api) == {existing}
    assert _money(response_object(await api.get(f"/transactions/{existing}"))["amount"]) == Decimal("100")
    assert await _balance(api, account) == Decimal("900")
    assert _money(response_object(await api.get(f"/goals/{goal}"))["current_amount"]) == Decimal("900")


async def test_budget_and_category_writes_given_failure_after_flush_will_keep_previous_state(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-048：Budget 全量替換刪除舊明細後、Budget 刪除後、Category 更新／刪除後失敗，資料保持原狀。"""
    api = await create_finance_api(async_client, api_user_factory)
    category = resource_id(await create_category(api, name="原分類", category_type="expense"))
    budget = resource_id(await create_budget(api, name="原預算", category_id=category, limit_amount="100.00"))
    unused = resource_id(await create_category(api, name="未使用分類", category_type="expense"))
    _fail_after(monkeypatch, FinanceBudgetService, "_create_budget_items_uncommitted")
    _fail_after(monkeypatch, FinanceBudgetRepository, "soft_delete")
    _fail_after(monkeypatch, FinanceCategoryRepository, "update")
    _fail_after(monkeypatch, FinanceCategoryRepository, "soft_delete")
    other = await expense_category_id(api)

    replaced = await api.patch(f"/budgets/{budget}", json={"items": [{"category_id": other, "limit_amount": "999.00"}]})
    budget_deleted = await api.delete(f"/budgets/{budget}")
    renamed = await api.patch(f"/categories/{category}", json={"name": "新分類"})
    category_deleted = await api.delete(f"/categories/{unused}")

    statuses = (replaced.status_code, budget_deleted.status_code, renamed.status_code, category_deleted.status_code)
    assert statuses == (500, 500, 500, 500)
    items = response_object(await api.get(f"/budgets/{budget}"))["items"]
    assert [(item["category_id"], _money(item["limit_amount"])) for item in items] == [(category, Decimal("100"))]
    assert response_object(await api.get(f"/categories/{category}"))["name"] == "原分類"
    assert response_object(await api.get(f"/categories/{unused}"))["id"] == unused


async def test_goal_writes_given_failure_after_flush_will_keep_previous_state(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-051：Goal 建立 INSERT 後、修改寫入並同步進度後、刪除軟刪後失敗，都不留下部分寫入。"""
    api = await create_finance_api(async_client, api_user_factory)
    account = resource_id(await create_account(api, name="目標帳戶", initial_balance="100.00"))
    spare = resource_id(await create_account(api, name="空帳戶", initial_balance="0.00"))
    goal = resource_id(await create_goal(api, account_id=account, name="原目標", target_amount="5000.00"))
    _fail_after(monkeypatch, FinanceGoalRepository, "create")
    _fail_after(monkeypatch, FinanceGoalService, "_persist_linked_goal_sync")
    _fail_after(monkeypatch, FinanceGoalRepository, "soft_delete")

    created = await api.post("/goals/", json={"name": "新目標", "target_amount": "10.00", "linked_account_id": spare})
    patched = await api.patch(f"/goals/{goal}", json={"name": "改名", "target_amount": "50.00"})
    deleted = await api.delete(f"/goals/{goal}")

    assert (created.status_code, patched.status_code, deleted.status_code) == (500, 500, 500)
    assert {item["id"] for item in response_items(await api.get("/goals/"))} == {goal}
    persisted = response_object(await api.get(f"/goals/{goal}"))
    assert (persisted["name"], _money(persisted["target_amount"]), persisted["status"]) == (
        "原目標",
        Decimal("5000"),
        "active",
    )
