from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient

from tests.integration.api.finance_test_support import (
    FinanceApi,
    create_account,
    create_child_account,
    create_finance_api,
    create_goal,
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


async def test_linked_goal_status_sync_given_balance_change_will_match_filters(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="儲蓄帳戶", initial_balance="8000.00"))
    created = await create_goal(api, account_id=account_id, name="買車基金", target_amount="5000.00")
    goal_id = resource_id(created)
    completed = response_items(await api.get("/goals/", params={"status": "completed"}))

    patched = response_object(await api.patch(f"/goals/{goal_id}", json={"target_amount": "10000.00"}))
    persisted = response_object(await api.get(f"/goals/{goal_id}"))
    active = response_items(await api.get("/goals/", params={"status": "active"}))
    dashboard = response_object(await api.get("/dashboard/"))

    assert created["status"] == "completed"
    assert goal_id in {item["id"] for item in completed}
    assert patched["status"] == "active"
    assert persisted["status"] == "active"
    assert goal_id in {item["id"] for item in active}
    assert goal_id in {item["id"] for item in dashboard["active_goals"]}


async def test_goal_update_given_manual_completed_below_target_will_stay_active(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """completed 由餘額推導，未達標時手動送 completed 仍回 active。"""
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="未達標帳戶", initial_balance="100.00"))
    goal_id = resource_id(await create_goal(api, account_id=account_id, name="手動完成", target_amount="5000.00"))

    patched = response_object(await api.patch(f"/goals/{goal_id}", json={"status": "completed"}))
    persisted = response_object(await api.get(f"/goals/{goal_id}"))

    assert patched["status"] == "active"
    assert persisted["status"] == "active"


async def test_soft_delete_goal_given_linked_account_will_hide_from_list(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="薪資戶", initial_balance="10000.00"))
    goal_id = resource_id(await create_goal(api, account_id=account_id, name="出國基金", target_amount="50000"))
    category_id = await expense_category_id(api)
    transaction = await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="500.00",
        transaction_at="2026-07-07T12:00:00+00:00",
    )
    transaction_id = resource_id(transaction)

    delete_response = await api.delete(f"/goals/{goal_id}")
    goals = response_items(await api.get("/goals/"))

    assert delete_response.status_code == 200
    assert goal_id not in {item["id"] for item in goals}
    assert (await api.get(f"/goals/{goal_id}")).status_code == 404
    assert (await api.get(f"/transactions/{transaction_id}")).status_code == 200


async def test_linked_goal_given_balance_drop_will_revert_to_active(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    account_id = resource_id(await create_account(api, name="薪資戶", initial_balance="20000.00"))
    goal = await create_goal(api, account_id=account_id, name="出國基金", target_amount="5000.00")
    goal_id = resource_id(goal)
    transaction = await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="16000.00",
        transaction_at="2026-07-08T16:00:00+00:00",
    )
    active = response_object(await api.get(f"/goals/{goal_id}"))

    delete_response = await api.delete(f"/transactions/{resource_id(transaction)}")
    completed_again = response_object(await api.get(f"/goals/{goal_id}"))

    assert goal["status"] == "completed"
    _assert_goal_progress(active, status="active", amount=4000.0)
    assert delete_response.status_code == 200
    _assert_goal_progress(completed_again, status="completed", amount=20000.0)


async def test_goal_progress_given_negative_asset_balance_will_clamp_percentage_only(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    category_id = await expense_category_id(api)
    account_id = resource_id(await create_account(api, name="負餘額帳戶", initial_balance="0.00"))
    goal_id = resource_id(await create_goal(api, account_id=account_id, name="存款目標", target_amount="1000.00"))
    await create_transaction(
        api,
        account_id=account_id,
        category_id=category_id,
        transaction_type="expense",
        amount="100.00",
    )

    single = response_object(await api.get(f"/goals/{goal_id}"))
    listed = next(item for item in response_items(await api.get("/goals/")) if item["id"] == goal_id)
    dashboard = response_object(await api.get("/dashboard/"))
    dashboard_goal = next(item for item in dashboard["active_goals"] if item["id"] == goal_id)

    assert [float(str(item["current_amount"])) for item in (single, listed, dashboard_goal)] == [-100.0] * 3
    assert [item["progress_percentage"] for item in (single, listed, dashboard_goal)] == [0.0] * 3


async def test_goal_create_given_parent_container_account_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    parent_id = resource_id(await create_account(api, name="活儲", initial_balance="5000"))
    await create_child_account(api, parent_id=parent_id, name="旅遊子帳")

    response = await api.post(
        "/goals/",
        json={"name": "錯誤綁定", "target_amount": "1000.00", "linked_account_id": parent_id},
    )

    assert response.status_code == 400
    assert "父帳容器不可綁定目標" in response.json()["message"]
    assert response_items(await api.get("/goals/")) == []


async def test_list_goals_given_invalid_status_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """打錯字的Goal status必須回422，而非讓DB默默回空集合。"""
    api = await create_finance_api(async_client, api_user_factory)

    response = await api.get("/goals/", params={"status": "activ"})

    assert response.status_code == 422


async def test_goal_create_given_liability_account_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """信用卡等Liability帳戶餘額代表負債，不可綁定Savings Goal。"""
    api = await create_finance_api(async_client, api_user_factory)
    credit_card_id = resource_id(
        await create_account(api, name="信用卡", account_type="credit_card", initial_balance="0")
    )

    response = await api.post(
        "/goals/",
        json={"name": "錯誤綁定", "target_amount": "1000.00", "linked_account_id": credit_card_id},
    )

    assert response.status_code == 400
    assert "負債帳戶不可綁定財務目標" in response.json()["message"]
    assert response_items(await api.get("/goals/")) == []


async def test_goal_create_given_duplicate_active_on_account_will_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="儲蓄", initial_balance="1000"))
    first = await create_goal(api, account_id=account_id, name="目標甲", target_amount="5000.00")

    duplicate = await api.post(
        "/goals/",
        json={"name": "目標乙", "target_amount": "8000.00", "linked_account_id": account_id},
    )
    goals = response_items(await api.get("/goals/"))

    assert duplicate.status_code == 409
    assert {item["id"] for item in goals} == {resource_id(first)}
    assert goals[0]["status"] == "active"


async def test_goal_create_given_completed_on_account_will_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    first = await create_goal(api, account_id=account_id, name="旅遊基金", target_amount="10000.00")

    second = await api.post(
        "/goals/",
        json={"name": "買車基金", "target_amount": "50000.00", "linked_account_id": account_id},
    )
    completed = response_items(await api.get("/goals/", params={"status": "completed"}))

    assert first["status"] == "completed"
    assert second.status_code == 409
    assert {item["id"] for item in completed} == {resource_id(first)}


async def test_goal_update_given_move_to_account_with_completed_will_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    completed_account_id = resource_id(await create_account(api, name="活儲", initial_balance="10000.00"))
    completed_goal = await create_goal(
        api,
        account_id=completed_account_id,
        name="旅遊基金",
        target_amount="10000.00",
    )
    other_account_id = resource_id(await create_account(api, name="薪資戶", initial_balance="3000.00"))
    active_goal = await create_goal(api, account_id=other_account_id, name="買車基金", target_amount="50000.00")
    active_goal_id = resource_id(active_goal)

    response = await api.patch(f"/goals/{active_goal_id}", json={"linked_account_id": completed_account_id})
    persisted = response_object(await api.get(f"/goals/{active_goal_id}"))

    assert completed_goal["status"] == "completed"
    assert response.status_code == 409
    assert persisted["linked_account_id"] == other_account_id
    assert persisted["status"] == "active"


async def test_goal_update_given_unarchive_into_occupied_account_will_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="共同專戶", initial_balance="10000.00"))
    archived_goal = await create_goal(api, account_id=account_id, name="舊目標", target_amount="1000.00")
    archived_goal_id = resource_id(archived_goal)
    archived = response_object(await api.patch(f"/goals/{archived_goal_id}", json={"status": "archived"}))
    current_goal = await create_goal(api, account_id=account_id, name="目前目標", target_amount="5000.00")

    response = await api.patch(f"/goals/{archived_goal_id}", json={"status": "completed"})
    persisted = response_object(await api.get(f"/goals/{archived_goal_id}"))

    assert archived["status"] == "archived"
    assert current_goal["status"] == "completed"
    assert response.status_code == 409
    assert persisted["status"] == "archived"
    assert {item["id"] for item in response_items(await api.get("/goals/"))} == {
        archived_goal_id,
        resource_id(current_goal),
    }


async def test_goal_create_given_same_client_uuid_replayed_will_return_same_goal_and_tombstone_after_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """同 client_uuid 重送回同一 Goal；刪除後重送不復活而回 tombstone，/sync 帶出刪除列。"""
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="重送帳戶", initial_balance="100.00"))
    payload = {
        "name": "重送目標",
        "target_amount": "5000.00",
        "linked_account_id": account_id,
        "client_uuid": str(uuid4()),
    }

    first = response_object(await api.post("/goals/", json=payload))
    replay = response_object(await api.post("/goals/", json=payload))
    assert replay["id"] == first["id"]
    assert [item["id"] for item in response_items(await api.get("/goals/"))] == [first["id"]]

    assert (await api.delete(f"/goals/{first['id']}")).status_code == 200
    after_delete = response_object(await api.post("/goals/", json=payload))
    synced = {item["id"]: item for item in response_items(await api.get("/goals/sync"))}

    assert after_delete["id"] == first["id"]
    assert response_items(await api.get("/goals/")) == []
    assert synced[first["id"]]["deleted_at"] is not None


async def test_goal_patch_given_single_field_and_freed_slot_will_keep_omitted_fields_and_unarchive(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """只改一欄時其他欄位保留；帳戶上的未封存目標封存後，舊目標可解除封存。"""
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="名額帳戶", initial_balance="100.00"))
    old_goal = response_object(
        await api.post(
            "/goals/",
            json={
                "name": "舊目標",
                "target_amount": "5000.00",
                "linked_account_id": account_id,
                "target_date": "2027-01-31",
                "note": "保留備註",
            },
        )
    )
    old_id = resource_id(old_goal)

    renamed = response_object(await api.patch(f"/goals/{old_id}", json={"name": "改名目標"}))
    assert (renamed["name"], renamed["target_date"], renamed["note"]) == ("改名目標", "2027-01-31", "保留備註")
    assert float(renamed["target_amount"]) == pytest.approx(5000.0)

    await api.patch(f"/goals/{old_id}", json={"status": "archived"})
    current_id = resource_id(await create_goal(api, account_id=account_id, name="佔位目標", target_amount="9000"))
    await api.patch(f"/goals/{current_id}", json={"status": "archived"})
    reopened = await api.patch(f"/goals/{old_id}", json={"status": "active"})

    assert reopened.status_code == 200
    assert response_object(reopened)["status"] == "active"


def _assert_goal_progress(goal: dict[str, object], *, status: str, amount: float) -> None:
    assert goal["status"] == status
    assert float(str(goal["current_amount"])) == pytest.approx(amount)


async def _goal_amount_and_status(api: FinanceApi, goal_id: int) -> tuple[float, str]:
    goal = response_object(await api.get(f"/goals/{goal_id}"))
    return float(str(goal["current_amount"])), str(goal["status"])


async def test_archived_goal_given_balance_change_will_keep_snapshot_in_read_list_and_sync(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """封存首次凍結餘額；之後交易與改名都不改動 current_amount，read／list／sync 一致。"""
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="封存快照帳戶", initial_balance="1000.00"))
    goal_id = resource_id(await create_goal(api, account_id=account_id, name="快照目標", target_amount="5000.00"))
    await api.patch(f"/goals/{goal_id}", json={"status": "archived"})

    await create_transaction(
        api,
        account_id=account_id,
        transaction_type="expense",
        amount="400.00",
        category_id=await expense_category_id(api),
    )
    after_transaction = await _goal_amount_and_status(api, goal_id)
    renamed = response_object(await api.patch(f"/goals/{goal_id}", json={"name": "改名後封存目標"}))
    listed = {item["id"]: item for item in response_items(await api.get("/goals/", params={"status": "archived"}))}
    synced = {item["id"]: item for item in response_items(await api.get("/goals/sync"))}

    assert after_transaction == (pytest.approx(1000.0), "archived")
    assert (float(str(renamed["current_amount"])), renamed["status"]) == (pytest.approx(1000.0), "archived")
    assert float(str(listed[goal_id]["current_amount"])) == pytest.approx(1000.0)
    assert float(str(synced[goal_id]["current_amount"])) == pytest.approx(1000.0)
    assert synced[goal_id]["status"] == "archived"


async def test_archived_goal_given_rename_after_balance_change_will_not_resnapshot_then_unarchive_resumes_sync(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="解除封存帳戶", initial_balance="1000.00"))
    goal_id = resource_id(await create_goal(api, account_id=account_id, name="解封目標", target_amount="5000.00"))
    await api.patch(f"/goals/{goal_id}", json={"status": "archived"})
    await create_transaction(
        api,
        account_id=account_id,
        transaction_type="income",
        amount="500.00",
        category_id=await income_category_id(api),
    )

    await api.patch(f"/goals/{goal_id}", json={"note": "僅改備註"})
    renamed_amount = await _goal_amount_and_status(api, goal_id)
    reopened = response_object(await api.patch(f"/goals/{goal_id}", json={"status": "active"}))

    assert renamed_amount == (pytest.approx(1000.0), "archived")
    assert (float(str(reopened["current_amount"])), reopened["status"]) == (pytest.approx(1500.0), "active")


async def test_archived_goal_given_account_closed_will_keep_snapshot_and_allow_rename(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    account_id = resource_id(await create_account(api, name="關帳帳戶", initial_balance="1000.00"))
    goal_id = resource_id(await create_goal(api, account_id=account_id, name="關帳目標", target_amount="5000.00"))
    await api.patch(f"/goals/{goal_id}", json={"status": "archived"})

    close_response = await api.delete(f"/accounts/{account_id}")
    renamed = await api.patch(f"/goals/{goal_id}", json={"name": "關帳後改名"})

    assert close_response.status_code == 200
    assert renamed.status_code == 200
    body = response_object(renamed)
    assert (body["name"], body["status"]) == ("關帳後改名", "archived")
    assert float(str(body["current_amount"])) == pytest.approx(1000.0)
