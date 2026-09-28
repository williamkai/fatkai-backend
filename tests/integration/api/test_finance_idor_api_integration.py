"""Finance owner scope 與 Module guard 的 IDOR 回歸矩陣（R-033、R-040、R-045、R-046）。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient

from tests.integration.api.finance_test_support import (
    FINANCE_BASE,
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


async def _victim_graph(victim: FinanceApi) -> dict[str, Any]:
    account = await create_account(victim, name="受害者帳戶", initial_balance="1000.00")
    target = await create_account(victim, name="受害者目標帳戶", initial_balance="0.00")
    goal = await create_goal(victim, account_id=resource_id(target), name="受害者目標", target_amount="500.00")
    category = await create_category(victim, name="受害者分類", category_type="expense")
    tx = await create_transaction(
        victim,
        account_id=resource_id(account),
        transaction_type="expense",
        amount="100.00",
        category_id=resource_id(category),
    )
    budget = await create_budget(victim, name="受害者預算", category_id=resource_id(category))
    return {
        "account": resource_id(account),
        "target": resource_id(target),
        "goal": resource_id(goal),
        "category": resource_id(category),
        "tx": resource_id(tx),
        "budget": resource_id(budget),
    }


async def test_finance_given_foreign_resource_ids_will_return_404_without_side_effects(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-033、R-045、R-046：對他人 Account／Goal／Transaction／Category／Budget 的讀寫刪一律 404。"""
    victim = await create_finance_api(async_client, api_user_factory)
    ids = await _victim_graph(victim)
    attacker = await create_finance_api(async_client, api_user_factory)

    attempts = [
        attacker.get(f"/goals/{ids['goal']}"),
        attacker.patch(f"/goals/{ids['goal']}", json={"name": "改名"}),
        attacker.delete(f"/goals/{ids['goal']}"),
        attacker.post(f"/accounts/{ids['account']}/close", json={}),
        attacker.post(f"/accounts/{ids['account']}/partition", json={"name": "偷分割"}),
        attacker.post(f"/accounts/{ids['account']}/reactivate", json={}),
        attacker.patch(f"/transactions/{ids['tx']}", json={"amount": "1.00"}),
        attacker.delete(f"/transactions/{ids['tx']}"),
        attacker.patch(f"/categories/{ids['category']}", json={"name": "改名"}),
        attacker.delete(f"/categories/{ids['category']}"),
        attacker.get(f"/budgets/{ids['budget']}"),
        attacker.delete(f"/budgets/{ids['budget']}"),
    ]
    for attempt in attempts:
        response = await attempt
        assert response.status_code == 404, response.text

    assert _money((await get_account(victim, ids["account"]))["current_balance"]) == Decimal("900")
    assert response_object(await victim.get(f"/goals/{ids['goal']}"))["name"] == "受害者目標"
    assert _money(response_object(await victim.get(f"/transactions/{ids['tx']}"))["amount"]) == Decimal("100")
    assert response_object(await victim.get(f"/budgets/{ids['budget']}"))["name"] == "受害者預算"


async def test_finance_given_foreign_references_in_own_writes_will_reject_and_hide_victim_rows(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-033、R-040、R-045、R-046：自己的寫入引用他人 Account／Category 時拒絕，清單與 sync 不含他人資料。"""
    victim = await create_finance_api(async_client, api_user_factory)
    ids = await _victim_graph(victim)
    attacker = await create_finance_api(async_client, api_user_factory)
    own = resource_id(await create_account(attacker, name="攻擊者帳戶", initial_balance="100.00"))
    own_tx = await create_transaction(
        attacker,
        account_id=own,
        transaction_type="expense",
        amount="10.00",
        category_id=await expense_category_id(attacker),
    )

    # 交易的來源／轉帳帳戶屬於他人時回通用的「不存在或已封存」409，與已封存帳戶同訊息，不透露歸屬
    rejected = [
        (
            attacker.post("/transactions/", json=_tx_payload(ids["account"], "expense", category_id=ids["category"])),
            409,
        ),
        (attacker.post("/transactions/", json=_tx_payload(own, "transfer", transfer_account_id=ids["target"])), 409),
        (attacker.patch(f"/transactions/{resource_id(own_tx)}", json={"category_id": ids["category"]}), 404),
        (
            attacker.post(
                "/goals/", json={"name": "偷綁", "target_amount": "10.00", "linked_account_id": ids["target"]}
            ),
            404,
        ),
        (
            attacker.post(
                "/categories/", json={"name": "偷子", "category_type": "expense", "parent_id": ids["category"]}
            ),
            404,
        ),
    ]
    for attempt, expected_status in rejected:
        response = await attempt
        assert response.status_code == expected_status, response.text
        assert "受害者" not in response.text

    assert _money((await get_account(victim, ids["target"]))["current_balance"]) == Decimal("0")
    assert _money((await get_account(attacker, own))["current_balance"]) == Decimal("90")
    victim_ids_by_path = {
        "/accounts/": {ids["account"], ids["target"]},
        "/goals/": {ids["goal"]},
        "/transactions/": {ids["tx"]},
        "/budgets/": {ids["budget"]},
    }
    for path, victim_ids in victim_ids_by_path.items():
        assert {item["id"] for item in response_items(await attacker.get(path))}.isdisjoint(victim_ids)
    synced = response_items(await attacker.get("/accounts/sync"))
    assert {item["id"] for item in synced}.isdisjoint({ids["account"], ids["target"]})


async def test_finance_given_user_without_finance_module_will_reject_reads_and_writes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-040、R-045、R-046：沒有 FINANCE 授權的使用者在 route guard 就被 403 擋下。"""
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))

    requests = [
        async_client.get(f"{FINANCE_BASE}/categories/", headers=headers),
        async_client.post(
            f"{FINANCE_BASE}/transactions/", headers=headers, json=_tx_payload(1, "expense", category_id=1)
        ),
        async_client.patch(f"{FINANCE_BASE}/transactions/1", headers=headers, json={"amount": "1.00"}),
        async_client.delete(f"{FINANCE_BASE}/transactions/1", headers=headers),
        async_client.post(f"{FINANCE_BASE}/budgets/", headers=headers, json={"name": "x"}),
    ]
    for request in requests:
        response = await request
        assert response.status_code == 403, response.text
        assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_transaction_create_given_client_uuid_owned_by_other_user_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-034：真實 asyncpg 例外下也要辨識 client_uuid 唯一索引，回 409 而非 404／500，且不新增資料。"""
    owner = await create_finance_api(async_client, api_user_factory)
    other = await create_finance_api(async_client, api_user_factory)
    owner_account = resource_id(await create_account(owner, name="UUID 擁有者", initial_balance="100.00"))
    other_account = resource_id(await create_account(other, name="UUID 碰撞者", initial_balance="100.00"))
    category_id = await expense_category_id(owner)
    client_uuid = "00000000-0000-0000-0000-000000000734"
    payload = {**_tx_payload(owner_account, "expense", category_id=category_id), "client_uuid": client_uuid}
    assert (await owner.post("/transactions/", json=payload)).status_code == 200

    collided = await other.post("/transactions/", json={**payload, "account_id": other_account})

    assert collided.status_code == 409
    assert collided.json()["message"] == "用戶端識別碼衝突，請重新產生後再試一次。"
    assert response_items(await other.get("/transactions/")) == []


def _money(value: object) -> Decimal:
    return Decimal(str(value))


def _tx_payload(
    account_id: int,
    transaction_type: str,
    *,
    category_id: int | None = None,
    transfer_account_id: int | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "account_id": account_id,
        "transaction_type": transaction_type,
        "amount": "50.00",
        "transaction_at": "2026-07-08T12:00:00+00:00",
    }
    if category_id is not None:
        payload["category_id"] = category_id
    if transfer_account_id is not None:
        payload["transfer_account_id"] = transfer_account_id
    return payload
