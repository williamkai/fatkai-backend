from __future__ import annotations

import pytest
from httpx import AsyncClient, Response

from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_category,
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


@pytest.mark.parametrize(
    ("account_type", "transaction_type", "created_balance", "updated_balance"),
    [
        ("cash", "adjustment_add", 1100.0, 1200.0),
        ("cash", "adjustment_sub", 900.0, 800.0),
        ("credit_card", "adjustment_add", 1100.0, 1200.0),
        ("credit_card", "adjustment_sub", 900.0, 800.0),
    ],
)
async def test_adjustment_lifecycle_given_asset_or_liability_will_change_stored_balance_directly(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    account_type: str,
    transaction_type: str,
    created_balance: float,
    updated_balance: float,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(
        await create_account(
            api,
            name=f"{account_type}-{transaction_type}",
            account_type=account_type,
            initial_balance="1000",
        )
    )

    created = await create_transaction(
        api,
        account_id=account_id,
        transaction_type=transaction_type,
        amount="100",
    )
    assert float((await get_account(api, account_id))["current_balance"]) == pytest.approx(created_balance)

    transaction_id = resource_id(created)
    patched = await api.patch(f"/transactions/{transaction_id}", json={"amount": "200"})
    assert patched.status_code == 200
    assert float((await get_account(api, account_id))["current_balance"]) == pytest.approx(updated_balance)

    deleted = await api.delete(f"/transactions/{transaction_id}")
    assert deleted.status_code == 200
    assert deleted.json()["data"] is True
    assert float((await get_account(api, account_id))["current_balance"]) == pytest.approx(1000.0)


async def test_finance_amount_given_schema_and_calculation_boundaries_will_return_typed_errors(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    over_capacity = await api.post(
        "/accounts/",
        json={"name": "超界帳戶", "account_type": "cash", "initial_balance": "1000000000000"},
    )
    assert over_capacity.status_code == 422

    account_id = resource_id(
        await create_account(api, name="容量邊界帳戶", account_type="cash", initial_balance="999999999999.99")
    )
    overflow = await api.post(
        "/transactions/",
        json={
            "account_id": account_id,
            "transaction_type": "adjustment_add",
            "amount": "0.01",
            "transaction_at": "2026-07-18T00:00:00Z",
        },
    )

    assert overflow.status_code == 400
    assert overflow.json()["message"] == "此操作會使帳戶餘額超出可儲存範圍，請調整金額"
    assert (await get_account(api, account_id))["current_balance"] == 999999999999.99
    assert response_items(await api.get("/transactions/")) == []


async def test_credit_card_expense_given_liability_will_increase_balance(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    card_id = resource_id(
        await create_account(api, name="測試信用卡", account_type="credit_card", initial_balance="3000.00")
    )

    created = await create_transaction(
        api,
        account_id=card_id,
        category_id=category_id,
        transaction_type="expense",
        amount="500.00",
        transaction_at="2026-06-20T12:00:00+00:00",
    )
    persisted = response_object(await api.get(f"/transactions/{resource_id(created)}"))
    card = await get_account(api, card_id)

    assert persisted["transaction_type"] == "expense"
    assert float(card["current_balance"]) == pytest.approx(3500.0)


async def test_update_credit_card_expense_given_debt_paid_off_will_use_net_balance_delta(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """信用卡支出繳清後仍可修改；只檢查合併後的最終欠款，最終為負時才拒絕。"""
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    bank_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    card_id = resource_id(await create_account(api, name="測試信用卡", account_type="credit_card"))
    expense = await create_transaction(
        api, account_id=card_id, category_id=category_id, transaction_type="expense", amount="100.00"
    )
    await transfer(api, source_id=bank_id, target_id=card_id, amount="100.00")
    expense_path = f"/transactions/{resource_id(expense)}"

    note_response = await api.patch(expense_path, json={"note": "繳清後補備註"})
    assert note_response.status_code == 200
    assert float((await get_account(api, card_id))["current_balance"]) == pytest.approx(0.0)

    raise_response = await api.patch(expense_path, json={"amount": "120.00"})
    assert raise_response.status_code == 200
    assert float((await get_account(api, card_id))["current_balance"]) == pytest.approx(20.0)

    overpaid_response = await api.patch(expense_path, json={"amount": "50.00"})
    assert overpaid_response.status_code == 400
    assert float((await get_account(api, card_id))["current_balance"]) == pytest.approx(20.0)


async def test_transfer_given_amount_exceeds_credit_card_debt_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    bank_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    card_id = resource_id(
        await create_account(api, name="測試信用卡", account_type="credit_card", initial_balance="1000.00")
    )

    response = await api.post(
        "/transactions/",
        json=_transfer_payload(bank_id, card_id, "1500.00", "2026-06-21T12:00:00+00:00"),
    )
    bank = await get_account(api, bank_id)
    card = await get_account(api, card_id)

    assert response.status_code == 400
    assert float(bank["current_balance"]) == pytest.approx(10000.0)
    assert float(card["current_balance"]) == pytest.approx(1000.0)
    assert response_items(await api.get("/transactions/")) == []


async def test_expense_given_foreign_transfer_account_id_will_strip_and_not_leak(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    attacker = await create_finance_api(async_client, api_user_factory)
    victim = await create_finance_api(async_client, api_user_factory)
    victim_id = resource_id(
        await create_account(victim, name="小華私房錢", account_type="cash", initial_balance="5000")
    )
    attacker_id = resource_id(await create_account(attacker, name="小明薪資戶", initial_balance="10000"))
    category_id = await expense_category_id(attacker)

    response = await attacker.post(
        "/transactions/",
        json=_expense_payload(attacker_id, category_id, "100.00", transfer_account_id=victim_id),
    )
    created = response_object(response)
    persisted = response_object(await attacker.get(f"/transactions/{resource_id(created)}"))
    victim_account = await get_account(victim, victim_id)

    assert created["transfer_account_id"] is None
    assert created["transfer_account"] is None
    assert persisted["transfer_account_id"] is None
    assert float(victim_account["current_balance"]) == pytest.approx(5000.0)
    assert (await attacker.get(f"/accounts/{victim_id}")).status_code == 404


async def test_adjustment_given_foreign_category_will_return_not_found_without_leak(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    attacker = await create_finance_api(async_client, api_user_factory)
    victim = await create_finance_api(async_client, api_user_factory)
    victim_category = await create_category(victim, name="受害者私密分類", category_type="expense")
    account_id = resource_id(await create_account(attacker, name="攻擊者現金", initial_balance="1000.00"))

    response = await attacker.post(
        "/transactions/",
        json={
            "account_id": account_id,
            "category_id": resource_id(victim_category),
            "transaction_type": "adjustment_add",
            "amount": "100.00",
            "transaction_at": "2026-07-08T12:00:00+00:00",
        },
    )

    assert response.status_code == 404
    assert response.json()["message"] == "找不到分類"
    assert "受害者私密分類" not in response.text
    assert float((await get_account(attacker, account_id))["current_balance"]) == pytest.approx(1000.0)
    assert response_items(await attacker.get("/transactions/")) == []


async def test_adjustment_given_owned_category_will_persist_category(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = resource_id(await create_category(api, name="盤點調整", category_type="expense"))
    account_id = resource_id(await create_account(api, name="盤點現金", initial_balance="1000.00"))

    created = await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="adjustment_add",
        amount="100.00",
    )

    assert created["category_id"] == category_id
    assert created["category"]["name"] == "盤點調整"
    assert float((await get_account(api, account_id))["current_balance"]) == pytest.approx(1100.0)


async def test_transfer_given_no_target_account_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="活儲", initial_balance="1000.00"))

    response = await api.post(
        "/transactions/",
        json={
            "account_id": account_id,
            "transaction_type": "transfer",
            "amount": "100.00",
            "transaction_at": "2026-07-07T12:00:00+00:00",
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert float((await get_account(api, account_id))["current_balance"]) == pytest.approx(1000.0)
    assert response_items(await api.get("/transactions/")) == []


async def test_transaction_given_category_type_mismatch_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    expense_id = await expense_category_id(api)
    income_id = await income_category_id(api)
    account_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))

    create_mismatch = await api.post(
        "/transactions/",
        json=_expense_payload(account_id, income_id, "100.00"),
    )
    created = await create_transaction(
        api,
        account_id=account_id,
        category_id=expense_id,
        transaction_type="expense",
        amount="100.00",
    )
    patch_mismatch = await api.patch(f"/transactions/{resource_id(created)}", json={"category_id": income_id})
    budget_mismatch = await _create_budget_for_category(api, income_id, name="錯誤預算")
    budget_ok = await _create_budget_for_category(api, expense_id, name="生活費")
    persisted = response_object(await api.get(f"/transactions/{resource_id(created)}"))

    assert create_mismatch.status_code == 400
    assert patch_mismatch.status_code == 400
    assert budget_mismatch.status_code == 400
    assert budget_ok.status_code == 200
    assert persisted["category_id"] == expense_id
    assert float((await get_account(api, account_id))["current_balance"]) == pytest.approx(9900.0)


async def test_update_transaction_given_new_category_will_return_consistent_category_in_response(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """PATCH變更category_id後，回應的巢狀category必須反映新分類，不可殘留identity map舊值。"""
    api = await create_finance_api(async_client, api_user_factory)
    old_category = await create_category(api, name="舊分類", category_type="expense")
    new_category = await create_category(api, name="新分類", category_type="expense")
    old_category_id = resource_id(old_category)
    new_category_id = resource_id(new_category)
    account_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    created = await create_transaction(
        api,
        account_id=account_id,
        category_id=old_category_id,
        transaction_type="expense",
        amount="100.00",
    )

    patch_response = await api.patch(f"/transactions/{resource_id(created)}", json={"category_id": new_category_id})
    patched = response_object(patch_response)

    assert patch_response.status_code == 200
    assert patched["category_id"] == new_category_id
    assert patched["category"]["id"] == new_category_id
    assert patched["category"]["name"] == "新分類"


async def test_update_expense_given_explicit_null_category_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    account_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    created = await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="100.00",
    )
    transaction_id = resource_id(created)

    response = await api.patch(f"/transactions/{transaction_id}", json={"category_id": None})
    persisted = response_object(await api.get(f"/transactions/{transaction_id}"))

    assert created["category_id"] == category_id
    assert response.status_code == 422
    assert persisted["category_id"] == category_id
    assert float((await get_account(api, account_id))["current_balance"]) == pytest.approx(9900.0)


async def test_transaction_list_given_inbound_transfer_will_include_in_destination_account_filter(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    source_id = resource_id(await create_account(api, name="活儲 A", initial_balance="10000.00"))
    destination_id = resource_id(await create_account(api, name="活儲 B"))
    other_id = resource_id(await create_account(api, name="活儲 C"))
    transfer_data = await create_transaction(
        api,
        account_id=source_id,
        transfer_account_id=destination_id,
        transaction_type="transfer",
        amount="500.00",
        transaction_at="2026-07-08T14:00:00+00:00",
    )
    transaction_id = resource_id(transfer_data)

    source_ids = await _transaction_ids_for_account(api, source_id)
    destination_ids = await _transaction_ids_for_account(api, destination_id)
    other_ids = await _transaction_ids_for_account(api, other_id)

    assert transaction_id in source_ids
    assert transaction_id in destination_ids
    assert transaction_id not in other_ids


async def test_update_transfer_given_category_id_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """Transfer交易create時被清空category，PATCH也不可繞過此不變量。"""
    api = await create_finance_api(async_client, api_user_factory)
    source_id = resource_id(await create_account(api, name="活儲 A", initial_balance="10000.00"))
    destination_id = resource_id(await create_account(api, name="活儲 B"))
    category_id = await expense_category_id(api)
    transfer = await create_transaction(
        api,
        account_id=source_id,
        transfer_account_id=destination_id,
        transaction_type="transfer",
        amount="500.00",
    )
    transaction_id = resource_id(transfer)
    assert transfer["category_id"] is None

    patch_response = await api.patch(f"/transactions/{transaction_id}", json={"category_id": category_id})
    persisted = response_object(await api.get(f"/transactions/{transaction_id}"))

    assert patch_response.status_code == 400
    assert persisted["category_id"] is None


async def test_list_transactions_given_reversed_date_range_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """反向日期範圍必須回422，而非讓DB默默回空集合。"""
    api = await create_finance_api(async_client, api_user_factory)

    response = await api.get("/transactions/", params={"start_date": "2026-08-01", "end_date": "2026-07-01"})

    assert response.status_code == 422


async def test_transaction_given_goal_id_will_reject_schema(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    account_id = resource_id(await create_account(api, name="旅遊專戶", initial_balance="50000.00"))
    goal_id = resource_id(await create_goal(api, account_id=account_id, name="出國", target_amount="100000.00"))
    payload = _expense_payload(account_id, category_id, "3000.00")
    payload["goal_id"] = goal_id

    response = await api.post("/transactions/", json=payload)

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert response_items(await api.get("/transactions/")) == []
    assert float((await get_account(api, account_id))["current_balance"]) == pytest.approx(50000.0)


def _expense_payload(
    account_id: int,
    category_id: int,
    amount: str,
    *,
    transaction_at: str = "2026-07-08T12:00:00+00:00",
    transfer_account_id: int | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "account_id": account_id,
        "category_id": category_id,
        "transaction_type": "expense",
        "amount": amount,
        "transaction_at": transaction_at,
    }
    if transfer_account_id is not None:
        payload["transfer_account_id"] = transfer_account_id
    return payload


def _transfer_payload(source_id: int, target_id: int, amount: str, transaction_at: str) -> dict[str, object]:
    return {
        "account_id": source_id,
        "transfer_account_id": target_id,
        "transaction_type": "transfer",
        "amount": amount,
        "transaction_at": transaction_at,
    }


async def _create_budget_for_category(api: FinanceApi, category_id: int, *, name: str) -> Response:
    return await api.post(
        "/budgets/",
        json={
            "name": name,
            "period_type": "monthly",
            "billing_start_day": 1,
            "items": [{"category_id": category_id, "limit_amount": "5000.00"}],
        },
    )


async def _transaction_ids_for_account(api: FinanceApi, account_id: int) -> set[int]:
    items = response_items(await api.get("/transactions/", params={"account_id": account_id}))
    return {resource_id(item) for item in items}


@pytest.mark.parametrize("transaction_type", ["expense", "transfer"])
async def test_create_transaction_given_client_uuid_resent_after_delete_will_return_tombstone_without_reapplying(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transaction_type: str,
) -> None:
    """已刪除交易的建立請求被重送時回傳該 tombstone（非 404／500），且不重複套用餘額。"""
    api = await create_finance_api(async_client, api_user_factory)
    bank_id = resource_id(await create_account(api, name="活儲", initial_balance="1000.00"))
    wallet_id = resource_id(await create_account(api, name="錢包", initial_balance="0.00"))
    payload: dict[str, object] = {
        "account_id": bank_id,
        "transaction_type": transaction_type,
        "amount": "100.00",
        "transaction_at": "2026-06-20T12:00:00+00:00",
        "client_uuid": "0b6b7a52-8f5e-4d52-9f2e-2f7c4f0f9a01",
    }
    if transaction_type == "expense":
        payload["category_id"] = await expense_category_id(api)
    else:
        payload["transfer_account_id"] = wallet_id
    created = response_object(await api.post("/transactions/", json=payload))
    assert (await api.delete(f"/transactions/{resource_id(created)}")).status_code == 200

    resent = await api.post("/transactions/", json=payload)

    assert resent.status_code == 200
    assert resource_id(response_object(resent)) == resource_id(created)
    assert (await api.get(f"/transactions/{resource_id(created)}")).status_code == 404
    assert float((await get_account(api, bank_id))["current_balance"]) == pytest.approx(1000.0)
    assert float((await get_account(api, wallet_id))["current_balance"]) == pytest.approx(0.0)


async def test_list_transactions_given_parent_category_filter_will_include_child_category_transactions(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="分類篩選", initial_balance="1000.00"))
    parent_id = resource_id(await create_category(api, name="篩選父層", category_type="expense"))
    child_id = resource_id(await create_category(api, name="篩選子層", category_type="expense", parent_id=parent_id))
    other_id = resource_id(await create_category(api, name="篩選其他", category_type="expense"))
    tx_ids: dict[str, int] = {}
    for key, category_id in (("parent", parent_id), ("child", child_id), ("other", other_id)):
        created = await create_transaction(
            api,
            account_id=account_id,
            category_id=category_id,
            transaction_type="expense",
            amount="10.00",
            transaction_at="2026-06-20T12:00:00+00:00",
        )
        tx_ids[key] = resource_id(created)

    by_parent = {
        resource_id(i) for i in response_items(await api.get("/transactions/", params={"category_id": parent_id}))
    }
    by_child = {
        resource_id(i) for i in response_items(await api.get("/transactions/", params={"category_id": child_id}))
    }

    exact_parent = {
        resource_id(i)
        for i in response_items(
            await api.get("/transactions/", params={"category_id": parent_id, "include_child_categories": "false"})
        )
    }

    assert exact_parent == {tx_ids["parent"]}
    assert by_parent == {tx_ids["parent"], tx_ids["child"]}
    assert by_child == {tx_ids["child"]}
