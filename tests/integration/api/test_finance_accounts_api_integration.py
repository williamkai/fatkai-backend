from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import update

from app.features.finance.models import FinanceAccount
from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_child_account,
    create_finance_api,
    create_goal,
    create_transaction,
    expense_category_id,
    get_account,
    resource_id,
    response_items,
    response_object,
    transfer,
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


async def test_create_account_given_non_twd_currency_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)

    response = await api.post(
        "/accounts/",
        json={"name": "美元帳戶", "account_type": "bank", "currency": "USD", "initial_balance": "0"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert response_items(await api.get("/accounts/")) == []


async def test_sync_accounts_given_since_cursor_will_return_only_newer_changes_including_deletes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)

    initial = response_object(await api.get("/accounts/sync"))
    assert initial == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    created = await create_account(api, name="同步測試帳戶", initial_balance="100.00")
    account_id = resource_id(created)

    first_sync = response_object(await api.get("/accounts/sync"))
    assert first_sync["total"] == 1
    synced_item = first_sync["items"][0]
    assert synced_item["id"] == account_id
    assert synced_item["client_uuid"] == created["client_uuid"]
    assert synced_item["deleted_at"] is None
    cursor = synced_item["updated_at"]

    caught_up = response_object(await api.get("/accounts/sync", params={"since": cursor}))
    assert caught_up == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    await api.delete(f"/accounts/{account_id}")

    after_delete = response_object(await api.get("/accounts/sync", params={"since": cursor}))
    assert after_delete["total"] == 1
    deleted_item = after_delete["items"][0]
    assert deleted_item["id"] == account_id
    assert deleted_item["deleted_at"] is not None


async def test_archive_account_given_same_name_will_allow_recreate(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    original = await create_account(
        api,
        name="封存測試信用卡",
        account_type="credit_card",
        initial_balance="1000.00",
    )
    original_id = resource_id(original)

    delete_response = await api.delete(f"/accounts/{original_id}")
    recreated = await create_account(
        api,
        name="封存測試信用卡",
        account_type="credit_card",
        initial_balance="2000.00",
    )

    assert delete_response.status_code == 200
    assert recreated["account_nature"] == "liability"
    assert resource_id(recreated) != original_id
    assert float(recreated["current_balance"]) == pytest.approx(2000.0)
    assert (await api.get(f"/accounts/{original_id}")).status_code == 404


async def test_create_account_given_client_uuid_reused_after_close_will_return_closed_tombstone_without_resurrecting(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-B20-01：帳戶封存後，同一 client_uuid 的離線重送回傳該封存帳戶（tombstone）而非錯誤；
    客戶端據此標記已同步，下次 pull 取得 deleted_at 後在本機標成已封存。帳戶本身維持封存、不會復活（L-01）。"""
    api = await create_finance_api(async_client, api_user_factory)
    retry_client_uuid = str(uuid4())
    original = response_object(
        await api.post(
            "/accounts/",
            json={
                "name": "冪等重送測試帳戶",
                "account_type": "bank",
                "initial_balance": "100.00",
                "client_uuid": retry_client_uuid,
            },
        )
    )
    original_id = resource_id(original)

    close_response = await api.delete(f"/accounts/{original_id}")
    assert close_response.status_code == 200
    assert (await api.get(f"/accounts/{original_id}")).status_code == 404

    retried = await api.post(
        "/accounts/",
        json={
            "name": "冪等重送測試帳戶",
            "account_type": "bank",
            "initial_balance": "100.00",
            "client_uuid": retry_client_uuid,
        },
    )

    assert retried.status_code == 200
    assert resource_id(response_object(retried)) == original_id
    # 回傳 tombstone 不等於復活：帳戶仍維持封存。
    assert (await api.get(f"/accounts/{original_id}")).status_code == 404


async def test_close_account_given_top_level_with_target_will_transfer_then_archive(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    source_id = resource_id(await create_account(api, name="舊帳戶", initial_balance="3000.00"))
    target_id = resource_id(await create_account(api, name="主帳戶", initial_balance="1000.00"))

    response = await _close_account(api, source_id, transfer_to_account_id=target_id)
    target = await get_account(api, target_id)
    transfer_rows = response_items(await api.get("/transactions/", params={"account_id": target_id}))

    assert response.status_code == 200
    assert (await api.get(f"/accounts/{source_id}")).status_code == 404
    assert float(target["current_balance"]) == pytest.approx(4000.0)
    assert len(transfer_rows) == 1
    assert transfer_rows[0]["transaction_type"] == "transfer"


async def test_update_account_given_already_closed_will_return_not_found_without_writing_archive_row(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """
    M-SP2-B01-03：Close 後 PATCH 應鎖定 active-only 查詢直接找不到 row 並回 404，不可寫入 archive row 的 metadata。
    """
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="待封存後PATCH帳戶", initial_balance="500.00"))

    close_response = await _close_account(api, account_id)
    assert close_response.status_code == 200

    patch_response = await api.patch(f"/accounts/{account_id}", json={"name": "不應寫入的新名稱"})

    assert patch_response.status_code == 404
    assert (await api.get(f"/accounts/{account_id}")).status_code == 404


async def test_close_transfer_given_source_archived_will_reject_patch_without_partial_balance_change(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    source_id = resource_id(await create_account(api, name="PATCH 封存來源", initial_balance="3000.00"))
    target_id = resource_id(await create_account(api, name="PATCH 封存目標", initial_balance="1000.00"))
    await _close_account(api, source_id, transfer_to_account_id=target_id)
    transaction = response_items(await api.get("/transactions/", params={"account_id": target_id}))[0]

    response = await api.patch(f"/transactions/{resource_id(transaction)}", json={"amount": "2000.00"})

    assert response.status_code == 409
    assert response.json()["code"] == "FINANCE_ACCOUNT_ARCHIVED"
    assert "不存在或已封存" in response.json()["message"]
    assert response_object(await api.get(f"/transactions/{resource_id(transaction)}"))["amount"] == 3000.0
    assert float((await get_account(api, target_id))["current_balance"]) == pytest.approx(4000.0)
    assert (await api.get(f"/accounts/{source_id}")).status_code == 404


async def test_close_transfer_given_source_archived_will_reject_delete_without_single_side_rollback(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    source_id = resource_id(await create_account(api, name="DELETE 封存來源", initial_balance="3000.00"))
    target_id = resource_id(await create_account(api, name="DELETE 封存目標", initial_balance="1000.00"))
    await _close_account(api, source_id, transfer_to_account_id=target_id)
    transaction = response_items(await api.get("/transactions/", params={"account_id": target_id}))[0]

    response = await api.delete(f"/transactions/{resource_id(transaction)}")

    assert response.status_code == 409
    assert response.json()["code"] == "FINANCE_ACCOUNT_ARCHIVED"
    assert "不存在或已封存" in response.json()["message"]
    assert (await api.get(f"/transactions/{resource_id(transaction)}")).status_code == 200
    assert float((await get_account(api, target_id))["current_balance"]) == pytest.approx(4000.0)
    assert (await api.get(f"/accounts/{source_id}")).status_code == 404


async def test_reactivate_account_given_close_transfer_will_allow_transaction_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    source_id = resource_id(await create_account(api, name="重新啟用來源", initial_balance="3000.00"))
    target_id = resource_id(await create_account(api, name="重新啟用目標", initial_balance="1000.00"))
    await _close_account(api, source_id, transfer_to_account_id=target_id)
    transaction = response_items(await api.get("/transactions/", params={"account_id": target_id}))[0]

    reactivated = await api.post(f"/accounts/{source_id}/reactivate", json={})
    deleted = await api.delete(f"/transactions/{resource_id(transaction)}")

    assert reactivated.status_code == 200
    assert deleted.status_code == 200
    assert float((await get_account(api, source_id))["current_balance"]) == pytest.approx(3000.0)
    assert float((await get_account(api, target_id))["current_balance"]) == pytest.approx(1000.0)
    assert (await api.get(f"/transactions/{resource_id(transaction)}")).status_code == 404


async def test_reactivate_account_given_active_same_name_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    archived_id = resource_id(await create_account(api, name="重複名稱", initial_balance="1000.00"))
    await _close_account(api, archived_id)
    active = await create_account(api, name="重複名稱", initial_balance="2000.00")

    response = await api.post(f"/accounts/{archived_id}/reactivate", json={})

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    assert resource_id(active) != archived_id
    assert float((await get_account(api, resource_id(active)))["current_balance"]) == pytest.approx(2000.0)
    assert (await api.get(f"/accounts/{archived_id}")).status_code == 404


async def test_close_account_given_top_level_balance_without_target_will_archive(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    source_id = resource_id(await create_account(api, name="建錯帳", initial_balance="2500.00"))

    response = await _close_account(api, source_id)
    accounts = response_items(await api.get("/accounts/", params={"per_page": 100}))

    assert response.status_code == 200
    assert response.json()["data"] is True
    assert (await api.get(f"/accounts/{source_id}")).status_code == 404
    assert source_id not in {item["id"] for item in accounts}
    assert response_items(await api.get("/transactions/")) == []


async def test_close_account_given_linked_active_goal_will_hide_goal_from_dashboard(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="旅遊專戶", initial_balance="1000.00"))
    goal = await create_goal(api, account_id=account_id, name="出國基金", target_amount="5000.00")
    goal_id = resource_id(goal)
    dashboard_before = response_object(await api.get("/dashboard/"))

    close_response = await _close_account(api, account_id)
    dashboard_after = response_object(await api.get("/dashboard/"))
    active_goals = response_items(await api.get("/goals/", params={"status": "active"}))

    assert goal["status"] == "active"
    assert goal_id in {item["id"] for item in dashboard_before["active_goals"]}
    assert close_response.status_code == 200
    assert goal_id not in {item["id"] for item in dashboard_after["active_goals"]}
    assert goal_id not in {item["id"] for item in active_goals}
    assert (await api.get(f"/goals/{goal_id}")).status_code == 404


async def test_close_account_given_linked_completed_goal_will_soft_delete_goal(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="已達標專戶", initial_balance="10000.00"))
    goal = await create_goal(api, account_id=account_id, name="已達標基金", target_amount="5000.00")
    goal_id = resource_id(goal)
    before = response_items(await api.get("/goals/", params={"status": "completed"}))

    close_response = await _close_account(api, account_id)
    after = response_items(await api.get("/goals/", params={"status": "completed"}))
    patch_response = await api.patch(f"/goals/{goal_id}", json={"name": "不應成功"})

    assert goal["status"] == "completed"
    assert goal_id in {item["id"] for item in before}
    assert close_response.status_code == 200
    assert goal_id not in {item["id"] for item in after}
    assert patch_response.status_code == 404


async def test_close_child_account_given_balance_will_auto_transfer_to_parent(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="活儲", initial_balance="5000.00"))
    child_id = resource_id(await create_child_account(api, parent_id=parent_id, name="旅遊子帳"))
    await transfer(api, source_id=parent_id, target_id=child_id, amount="2000")

    response = await _close_account(api, child_id)
    parent = await get_account(api, parent_id)

    assert response.status_code == 200
    assert (await api.get(f"/accounts/{child_id}")).status_code == 404
    assert float(parent["current_balance"]) == pytest.approx(5000.0)
    assert float(parent["children_balance_sum"]) == pytest.approx(0.0)
    assert float(parent["family_balance"]) == pytest.approx(5000.0)
    assert parent["is_leaf"] is True


async def test_close_child_account_given_negative_balance_will_pull_deficit_from_parent(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """M-01 迴歸：子帳戶透支關閉時，父帳戶須反向撥款吸收虧空，family total 不可憑空增加。"""
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="活儲", initial_balance="5000.00"))
    child_id = resource_id(await create_child_account(api, parent_id=parent_id, name="旅遊子帳"))
    category_id = await expense_category_id(api)
    await create_transaction(
        api,
        account_id=child_id,
        transaction_type="expense",
        amount="2000",
        category_id=category_id,
    )
    child_before = await get_account(api, child_id)
    assert float(child_before["current_balance"]) == pytest.approx(-2000.0)

    response = await _close_account(api, child_id)
    parent = await get_account(api, parent_id)

    assert response.status_code == 200
    assert (await api.get(f"/accounts/{child_id}")).status_code == 404
    assert float(parent["current_balance"]) == pytest.approx(3000.0)
    assert float(parent["children_balance_sum"]) == pytest.approx(0.0)
    assert float(parent["family_balance"]) == pytest.approx(3000.0)


async def test_close_parent_account_given_active_child_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="父帳", initial_balance="1000.00"))
    child_id = resource_id(await create_child_account(api, parent_id=parent_id, name="子帳"))

    response = await _close_account(api, parent_id)
    parent = await get_account(api, parent_id)

    assert response.status_code == 400
    assert resource_id(parent) == parent_id
    assert child_id in {item["id"] for item in parent["children"]}
    assert float(parent["current_balance"]) == pytest.approx(1000.0)
    assert float(parent["family_balance"]) == pytest.approx(1000.0)


async def test_close_parent_account_given_balance_active_child_and_transfer_will_reject_without_side_effects(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="父帳", initial_balance="1000.00"))
    target_id = resource_id(await create_account(api, name="主帳戶", initial_balance="500.00"))
    await create_child_account(api, parent_id=parent_id, name="子帳")

    response = await _close_account(api, parent_id, transfer_to_account_id=target_id)
    parent = await get_account(api, parent_id)
    target = await get_account(api, target_id)

    assert response.status_code == 400
    assert float(parent["current_balance"]) == pytest.approx(1000.0)
    assert float(parent["family_balance"]) == pytest.approx(1000.0)
    assert float(target["current_balance"]) == pytest.approx(500.0)
    assert response_items(await api.get("/transactions/")) == []


async def test_close_liability_given_transfer_to_asset_will_reject_without_side_effects(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    bank_id = resource_id(await create_account(api, name="活儲", initial_balance="5000.00"))
    card_id = resource_id(
        await create_account(api, name="測試信用卡", account_type="credit_card", initial_balance="1000.00")
    )

    response = await _close_account(api, card_id, transfer_to_account_id=bank_id)
    card = await get_account(api, card_id)
    bank = await get_account(api, bank_id)

    assert response.status_code == 400
    assert float(card["current_balance"]) == pytest.approx(1000.0)
    assert float(bank["current_balance"]) == pytest.approx(5000.0)
    assert response_items(await api.get("/transactions/")) == []


async def test_close_liability_given_transfer_to_liability_will_merge_then_archive(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    old_id = resource_id(await create_account(api, name="舊貸款", account_type="loan", initial_balance="1000.00"))
    target_id = resource_id(await create_account(api, name="主貸款", account_type="loan", initial_balance="5000.00"))

    response = await _close_account(api, old_id, transfer_to_account_id=target_id)
    target = await get_account(api, target_id)
    transactions = response_items(await api.get("/transactions/", params={"account_id": target_id}))

    assert response.status_code == 200
    assert (await api.get(f"/accounts/{old_id}")).status_code == 404
    assert float(target["current_balance"]) == pytest.approx(6000.0)
    assert len(transactions) == 1
    assert transactions[0]["account_id"] == target_id
    assert transactions[0]["transfer_account_id"] == old_id


async def test_create_account_given_negative_initial_balance_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)

    response = await api.post(
        "/accounts/",
        json={"name": "非法帳戶", "account_type": "bank", "initial_balance": "-100.00"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert response_items(await api.get("/accounts/")) == []


async def test_credit_card_settings_given_foreign_payment_account_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    attacker = await create_finance_api(async_client, api_user_factory)
    victim = await create_finance_api(async_client, api_user_factory)
    victim_id = resource_id(await create_account(victim, name="小華薪資戶", initial_balance="5000.00"))
    own_bank_id = resource_id(await create_account(attacker, name="小明薪資戶", initial_balance="10000.00"))
    card_id = resource_id(
        await create_account(attacker, name="正常信用卡", account_type="credit_card", initial_balance="1000.00")
    )

    create_foreign = await _create_card_with_payment_account(attacker, "惡意信用卡", victim_id)
    patch_foreign = await _patch_payment_account(attacker, card_id, victim_id)
    patch_self = await _patch_payment_account(attacker, card_id, card_id)
    patch_own = await _patch_payment_account(attacker, card_id, own_bank_id)
    persisted = await get_account(attacker, card_id)

    assert create_foreign.status_code == 404
    assert patch_foreign.status_code == 404
    assert patch_self.status_code == 400
    assert patch_own.status_code == 200
    assert response_object(patch_own)["credit_card_settings"]["default_payment_account_id"] == own_bank_id
    assert persisted["credit_card_settings"]["default_payment_account_id"] == own_bank_id
    assert (await attacker.get(f"/accounts/{victim_id}")).status_code == 404


async def test_credit_card_settings_given_first_and_later_patch_will_atomically_upsert_latest(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    card_id = resource_id(
        await create_account(api, name="原子Upsert信用卡", account_type="credit_card", initial_balance="0")
    )

    first = await _patch_card_settings(api, card_id, credit_limit="30000", billing_day=5, payment_due_day=20)
    second = await _patch_card_settings(api, card_id, credit_limit="50000", billing_day=8, payment_due_day=25)
    persisted = await get_account(api, card_id)

    assert [first.status_code, second.status_code] == [200, 200]
    settings = persisted["credit_card_settings"]
    assert float(settings["credit_limit"]) == pytest.approx(50000.0)
    assert (settings["billing_day"], settings["payment_due_day"]) == (8, 25)


async def test_credit_card_settings_given_partial_patch_will_keep_omitted_fields_and_clear_explicit_null(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-082：PATCH 只更新有提供的欄位；漏送的 default_payment_account_id 不可被清成 null，明確 null 才清除。"""
    api = await create_finance_api(async_client, api_user_factory)
    bank_id = resource_id(await create_account(api, name="預設繳款銀行", initial_balance="1000"))
    card_id = resource_id(
        await create_account(api, name="部分更新信用卡", account_type="credit_card", initial_balance="0")
    )
    await _patch_payment_account(api, card_id, bank_id)

    partial = await _patch_card_settings(api, card_id, credit_limit="60000", billing_day=3, payment_due_day=18)
    kept = (await get_account(api, card_id))["credit_card_settings"]
    cleared = await api.patch(
        f"/accounts/{card_id}", json={"credit_card_settings": {"default_payment_account_id": None}}
    )
    after_clear = (await get_account(api, card_id))["credit_card_settings"]

    assert partial.status_code == 200
    assert kept["default_payment_account_id"] == bank_id
    assert float(kept["credit_limit"]) == pytest.approx(60000.0)
    assert cleared.status_code == 200
    assert after_clear["default_payment_account_id"] is None
    assert (after_clear["billing_day"], after_clear["payment_due_day"]) == (3, 18)


async def test_account_hierarchy_given_parent_and_children_will_family_balance(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="玉山活儲", initial_balance="7000"))
    child_a_id = resource_id(await create_child_account(api, parent_id=parent_id, name="旅遊"))
    child_b_id = resource_id(await create_child_account(api, parent_id=parent_id, name="生活"))
    await transfer(api, source_id=parent_id, target_id=child_a_id, amount="3000")
    await transfer(api, source_id=parent_id, target_id=child_b_id, amount="2000")

    parent = await get_account(api, parent_id)
    category_id = await expense_category_id(api)
    await _create_expense(api, child_a_id, category_id, "500.00")
    after = await get_account(api, parent_id)

    assert parent["is_leaf"] is False
    assert {child["id"] for child in parent["children"]} == {child_a_id, child_b_id}
    _assert_family_balances(parent, own=2000.0, children=5000.0, family=7000.0)
    _assert_family_balances(after, own=2000.0, children=4500.0, family=6500.0)


async def test_expense_on_parent_with_children_will_succeed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="活儲", initial_balance="5000"))
    child_id = resource_id(await create_child_account(api, parent_id=parent_id, name="子帳"))
    await transfer(api, source_id=parent_id, target_id=child_id, amount="1000")
    before = await get_account(api, parent_id)

    category_id = await expense_category_id(api)
    response = await api.post("/transactions/", json=_expense_payload(parent_id, category_id, "100.00"))
    after = await get_account(api, parent_id)

    assert response.status_code == 200
    _assert_family_balances(before, own=4000.0, children=1000.0, family=5000.0)
    _assert_family_balances(after, own=3900.0, children=1000.0, family=4900.0)


async def test_partition_account_given_allocate_will_create_child_and_transfer(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="活儲", initial_balance="5000"))

    response = await api.post(
        f"/accounts/{parent_id}/partition",
        json={"name": "旅遊基金", "allocate_amount": "2000"},
    )
    child = response_object(response)
    persisted_child = await get_account(api, resource_id(child))
    parent = await get_account(api, parent_id)

    assert child["parent_id"] == parent_id
    assert float(child["initial_balance"]) == pytest.approx(0.0)
    assert float(child["current_balance"]) == pytest.approx(2000.0)
    assert float(persisted_child["current_balance"]) == pytest.approx(2000.0)
    _assert_family_balances(parent, own=3000.0, children=2000.0, family=5000.0)
    assert parent["is_leaf"] is False


async def test_partition_account_given_over_allocate_will_reject_without_child(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="活儲", initial_balance="1000"))

    failed = await api.post(
        f"/accounts/{parent_id}/partition",
        json={"name": "超額子帳", "allocate_amount": "5000"},
    )
    accounts_after_failure = response_items(await api.get("/accounts/", params={"per_page": 100}))
    retry = await api.post(f"/accounts/{parent_id}/partition", json={"name": "超額子帳"})
    child = response_object(retry)
    parent = await get_account(api, parent_id)

    assert failed.status_code == 400
    assert "超額子帳" not in {item["name"] for item in accounts_after_failure}
    assert float(child["current_balance"]) == pytest.approx(0.0)
    _assert_family_balances(parent, own=1000.0, children=0.0, family=1000.0)


async def test_partition_account_given_no_allocate_will_create_empty_child(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="活儲", initial_balance="3000"))

    response = await api.post(
        f"/accounts/{parent_id}/partition",
        json={"name": "空子帳", "note": "僅建立"},
    )
    child = response_object(response)
    persisted_child = await get_account(api, resource_id(child))
    parent = await get_account(api, parent_id)

    assert child["parent_id"] == parent_id
    assert float(child["current_balance"]) == pytest.approx(0.0)
    assert child["note"] == "僅建立"
    assert persisted_child["parent_id"] == child["parent_id"]
    assert float(persisted_child["current_balance"]) == pytest.approx(float(child["current_balance"]))
    assert persisted_child["note"] == child["note"]
    _assert_family_balances(parent, own=3000.0, children=0.0, family=3000.0)


@pytest.mark.parametrize(
    ("initial_balance", "target_amount", "expected_status"),
    [("1000.00", "5000.00", "active"), ("5000.00", "1000.00", "completed")],
)
async def test_child_creation_given_parent_has_non_archived_goal_will_preserve_leaf_account(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    initial_balance: str,
    target_amount: str,
    expected_status: str,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="目標專戶", initial_balance=initial_balance))
    goal = await create_goal(api, account_id=parent_id, name="唯一目標", target_amount=target_amount)

    direct = await api.post(
        "/accounts/",
        json={"name": "直接子帳", "account_type": "bank", "initial_balance": "0", "parent_id": parent_id},
    )
    partition = await api.post(
        f"/accounts/{parent_id}/partition",
        json={"name": "分割子帳", "allocate_amount": "100"},
    )

    assert goal["status"] == expected_status
    assert [direct.status_code, partition.status_code] == [400, 400]
    assert "已有未封存的財務目標" in direct.json()["message"]
    assert "已有未封存的財務目標" in partition.json()["message"]
    accounts = response_items(await api.get("/accounts/", params={"per_page": 100}))
    assert {item["id"] for item in accounts} == {parent_id}
    assert response_items(await api.get("/transactions/")) == []


async def _close_account(
    api: FinanceApi,
    account_id: int,
    *,
    transfer_to_account_id: int | None = None,
) -> Response:
    payload: dict[str, object] = {}
    if transfer_to_account_id is not None:
        payload["transfer_to_account_id"] = transfer_to_account_id
    return await api.post(f"/accounts/{account_id}/close", json=payload)


async def _create_card_with_payment_account(api: FinanceApi, name: str, payment_id: int) -> Response:
    return await api.post(
        "/accounts/",
        json={
            "name": name,
            "account_type": "credit_card",
            "initial_balance": "0.00",
            "credit_card_settings": {"default_payment_account_id": payment_id},
        },
    )


async def _patch_payment_account(api: FinanceApi, card_id: int, payment_id: int) -> Response:
    return await api.patch(
        f"/accounts/{card_id}",
        json={"credit_card_settings": {"default_payment_account_id": payment_id}},
    )


async def _patch_card_settings(
    api: FinanceApi,
    card_id: int,
    *,
    credit_limit: str,
    billing_day: int,
    payment_due_day: int,
) -> Response:
    return await api.patch(
        f"/accounts/{card_id}",
        json={
            "credit_card_settings": {
                "credit_limit": credit_limit,
                "billing_day": billing_day,
                "payment_due_day": payment_due_day,
            }
        },
    )


def _expense_payload(account_id: int, category_id: int, amount: str) -> dict[str, object]:
    return {
        "account_id": account_id,
        "category_id": category_id,
        "transaction_type": "expense",
        "amount": amount,
        "transaction_at": "2026-07-08T12:00:00+00:00",
    }


async def _create_expense(api: FinanceApi, account_id: int, category_id: int, amount: str) -> None:
    response = await api.post("/transactions/", json=_expense_payload(account_id, category_id, amount))
    response_object(response)


def _assert_family_balances(
    account: dict[str, Any],
    *,
    own: float,
    children: float,
    family: float,
) -> None:
    assert float(account["current_balance"]) == pytest.approx(own)
    assert float(account["children_balance_sum"]) == pytest.approx(children)
    assert float(account["family_balance"]) == pytest.approx(family)
    assert float(account["current_balance"]) + float(account["children_balance_sum"]) == pytest.approx(family)


async def test_sync_accounts_given_row_updated_between_pages_will_not_skip_with_keyset_cursor(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """翻頁途中已讀的列被更新而移到最後：keyset 游標（since + after_id）不會跳過下一筆（R-034）。"""
    api = await create_finance_api(async_client, api_user_factory)
    ids = [resource_id(await create_account(api, name=f"游標帳戶{index}")) for index in range(3)]

    page1 = response_object(await api.get("/accounts/sync", params={"per_page": 1}))
    first = page1["items"][0]
    assert first["id"] == ids[0]
    await _bump_account_updated_at(transactional_session_factory, ids[0])

    seen: list[int] = [first["id"]]
    cursor = (first["updated_at"], first["id"])
    while True:
        page = response_object(
            await api.get("/accounts/sync", params={"since": cursor[0], "after_id": cursor[1], "per_page": 1})
        )
        if not page["items"]:
            break
        item = page["items"][0]
        seen.append(item["id"])
        cursor = (item["updated_at"], item["id"])

    assert seen == [ids[0], ids[1], ids[2], ids[0]]


async def test_sync_accounts_given_after_id_without_since_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)

    response = await api.get("/accounts/sync", params={"after_id": 1})

    assert response.status_code == 422


async def _bump_account_updated_at(session_factory: AsyncSessionFactory, account_id: int) -> None:
    """模擬另一個請求在翻頁途中更新這筆帳戶：updated_at 推到目前交易時間之後。"""
    async with session_factory() as session:
        await session.execute(
            update(FinanceAccount)
            .where(FinanceAccount.id == account_id)
            .values(updated_at=FinanceAccount.updated_at + timedelta(seconds=1))
        )
        await session.commit()
