"""Transaction create／PATCH／DELETE 的持久副作用：餘額方向、Goal 狀態轉換與 sync tombstone（R-038、R-043）。"""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient

from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_finance_api,
    create_goal,
    create_transaction,
    expense_category_id,
    get_account,
    income_category_id,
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


def _money(value: object) -> Decimal:
    return Decimal(str(value))


async def _balance(api: FinanceApi, account_id: int) -> Decimal:
    return _money((await get_account(api, account_id))["current_balance"])


async def _goal(api: FinanceApi, goal_id: int) -> tuple[Decimal, str]:
    goal = response_object(await api.get(f"/goals/{goal_id}"))
    return _money(goal["current_amount"]), goal["status"]


async def test_transaction_create_given_income_and_transfer_will_move_balances_in_expected_direction(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-038：Income 增加餘額；Transfer 來源減少、目標增加，交易可讀回。"""
    api = await create_finance_api(async_client, api_user_factory)
    source = resource_id(await create_account(api, name="來源", initial_balance="1000.00"))
    target = resource_id(await create_account(api, name="目標", initial_balance="0.00"))

    await create_transaction(
        api, account_id=source, transaction_type="income", amount="200.00", category_id=await income_category_id(api)
    )
    moved = await transfer(api, source_id=source, target_id=target, amount="300.00")

    assert await _balance(api, source) == Decimal("900")
    assert await _balance(api, target) == Decimal("300")
    persisted = response_object(await api.get(f"/transactions/{resource_id(moved)}"))
    assert (persisted["transaction_type"], persisted["transfer_account_id"]) == ("transfer", target)


async def test_transaction_create_and_patch_given_linked_goal_will_transition_between_active_and_completed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-038、R-043：跨過目標金額時 Goal 變 completed，PATCH 降回目標以下時回到 active。"""
    api = await create_finance_api(async_client, api_user_factory)
    account = resource_id(await create_account(api, name="存錢帳戶", initial_balance="0.00"))
    goal = resource_id(await create_goal(api, account_id=account, name="旅費", target_amount="500.00"))
    assert await _goal(api, goal) == (Decimal("0"), "active")

    income = await create_transaction(
        api, account_id=account, transaction_type="income", amount="600.00", category_id=await income_category_id(api)
    )
    assert await _goal(api, goal) == (Decimal("600"), "completed")

    patched = await api.patch(f"/transactions/{resource_id(income)}", json={"amount": "100.00"})
    assert patched.status_code == 200
    assert await _goal(api, goal) == (Decimal("100"), "active")


async def test_transaction_patch_given_transfer_amount_will_adjust_both_accounts(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-043：Transfer 金額 PATCH 後兩端餘額都依差額調整。"""
    api = await create_finance_api(async_client, api_user_factory)
    source = resource_id(await create_account(api, name="來源", initial_balance="1000.00"))
    target = resource_id(await create_account(api, name="目標", initial_balance="0.00"))
    moved = await transfer(api, source_id=source, target_id=target, amount="300.00")

    response = await api.patch(f"/transactions/{resource_id(moved)}", json={"amount": "500.00"})

    assert response.status_code == 200
    assert (await _balance(api, source), await _balance(api, target)) == (Decimal("500"), Decimal("500"))


async def test_transaction_patch_given_rejected_update_will_keep_transaction_and_balance(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-043：PATCH 被拒（分類類型不符、或試圖修改不可變欄位）時交易與餘額都不變。"""
    api = await create_finance_api(async_client, api_user_factory)
    account = resource_id(await create_account(api, name="帳戶", initial_balance="1000.00"))
    expense = await create_transaction(
        api, account_id=account, transaction_type="expense", amount="100.00", category_id=await expense_category_id(api)
    )
    tx_id = resource_id(expense)

    wrong_type = await api.patch(
        f"/transactions/{tx_id}", json={"amount": "999.00", "category_id": await income_category_id(api)}
    )
    immutable = [
        await api.patch(f"/transactions/{tx_id}", json={field: value})
        for field, value in (("account_id", account), ("transfer_account_id", account), ("transaction_type", "income"))
    ]

    assert wrong_type.status_code == 400
    assert all(response.status_code == 422 for response in immutable)
    persisted = response_object(await api.get(f"/transactions/{tx_id}"))
    assert (_money(persisted["amount"]), persisted["transaction_type"]) == (Decimal("100"), "expense")
    assert await _balance(api, account) == Decimal("900")


async def test_transaction_delete_given_sync_after_delete_will_return_tombstone(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-043：DELETE 後 sync 回傳帶 deleted_at／updated_at 的 tombstone，餘額回沖。"""
    api = await create_finance_api(async_client, api_user_factory)
    account = resource_id(await create_account(api, name="帳戶", initial_balance="1000.00"))
    expense = await create_transaction(
        api, account_id=account, transaction_type="expense", amount="100.00", category_id=await expense_category_id(api)
    )

    assert (await api.delete(f"/transactions/{resource_id(expense)}")).status_code == 200

    synced = {item["id"]: item for item in response_items(await api.get("/transactions/sync"))}
    tombstone = synced[resource_id(expense)]
    assert tombstone["deleted_at"] is not None
    assert tombstone["updated_at"] is not None
    assert await _balance(api, account) == Decimal("1000")
