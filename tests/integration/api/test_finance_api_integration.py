"""Finance API 整合測試：驗證 relationship loader 調整後 API 回應結構不變。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.database.postgres import AsyncSessionLocal, engine
from app.features.finance.repositories import FinanceAccountRepository, FinanceGoalRepository
from app.shared.constants import ModuleCode

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_BASE = f"{settings.API_V1_STR}/finance"
_MODULE = ModuleCode.FINANCE


def _find_expense_category_id(client: TestClient, hdrs: dict[str, str]) -> int:
    resp = client.get(f"{_BASE}/categories/", headers=hdrs, params={"category_type": "expense", "per_page": 100})
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    match = next((c for c in items if c["name"] == "餐飲"), None)
    assert match is not None, "bootstrap 應提供「餐飲」系統分類"
    return int(match["id"])


def _find_income_category_id(client: TestClient, hdrs: dict[str, str]) -> int:
    resp = client.get(f"{_BASE}/categories/", headers=hdrs, params={"category_type": "income", "per_page": 100})
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    match = next((c for c in items if c["name"] == "薪資收入"), None)
    assert match is not None, "bootstrap 應提供「薪資收入」系統分類"
    return int(match["id"])


def _create_child_account(
    client: TestClient,
    hdrs: dict[str, str],
    *,
    parent_id: int,
    name: str,
) -> int:
    """建立子帳（餘額 0）並回傳 child id。"""
    resp = client.post(
        f"{_BASE}/accounts/",
        headers=hdrs,
        json={
            "name": name,
            "account_type": "bank",
            "parent_id": parent_id,
            "initial_balance": "0",
        },
    )
    assert resp.status_code == 200
    return int(resp.json()["data"]["id"])


def _transfer_parent_to_child(
    client: TestClient,
    hdrs: dict[str, str],
    *,
    parent_id: int,
    child_id: int,
    amount: str,
) -> None:
    """戶內轉帳：父帳 → 子帳。"""
    resp = client.post(
        f"{_BASE}/transactions/",
        headers=hdrs,
        json={
            "account_id": parent_id,
            "transfer_account_id": child_id,
            "transaction_type": "transfer",
            "amount": amount,
            "transaction_at": "2026-07-08T12:00:00+00:00",
        },
    )
    assert resp.status_code == 200


@pytest.mark.integration
def test_create_account_given_non_twd_currency_will_return_422() -> None:
    """v1 僅支援 TWD：建立帳戶傳入其他幣別應回 422。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_currency_user",
                email="finance_currency_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_currency_user", password="password123")
            hdrs = auth_headers(token)

            resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "美元帳戶",
                    "account_type": "bank",
                    "currency": "USD",
                    "initial_balance": "0",
                },
            )
            assert resp.status_code == 422
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_finance_loader_smoke_paths() -> None:  # noqa: PLR0915
    """交易列表、預算詳情、連結目標、Dashboard 的 nested 欄位仍可正常回傳。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_loader_user",
                email="finance_loader_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_loader_user", password="password123")
            hdrs = auth_headers(token)

            category_id = _find_expense_category_id(client, hdrs)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            tx_at = datetime(2026, 6, 19, 12, 0, 0, tzinfo=UTC).isoformat()
            create_tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": category_id,
                    "transaction_type": "expense",
                    "amount": "350.00",
                    "transaction_at": tx_at,
                    "merchant": "測試商家",
                },
            )
            assert create_tx_resp.status_code == 200
            created_tx = create_tx_resp.json()["data"]
            assert created_tx["account"]["name"] == "活儲"
            assert created_tx["category"]["name"] == "餐飲"

            list_tx_resp = client.get(f"{_BASE}/transactions/", headers=hdrs)
            assert list_tx_resp.status_code == 200
            tx_items = list_tx_resp.json()["data"]["items"]
            assert len(tx_items) >= 1
            first_tx = tx_items[0]
            assert first_tx["account"]["name"] == "活儲"
            assert first_tx["category"]["name"] == "餐飲"

            budget_resp = client.post(
                f"{_BASE}/budgets/",
                headers=hdrs,
                json={
                    "name": "六月生活費",
                    "items": [{"category_id": category_id, "limit_amount": "5000.00"}],
                },
            )
            assert budget_resp.status_code == 200
            budget_id = budget_resp.json()["data"]["id"]

            budget_detail_resp = client.get(f"{_BASE}/budgets/{budget_id}", headers=hdrs)
            assert budget_detail_resp.status_code == 200
            budget_data = budget_detail_resp.json()["data"]
            assert len(budget_data["items"]) == 1
            assert budget_data["items"][0]["category"]["name"] == "餐飲"

            goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "旅遊基金",
                    "target_amount": "5000.00",
                    "linked_account_id": account_id,
                },
            )
            assert goal_resp.status_code == 200
            linked_goal_data = goal_resp.json()["data"]
            assert linked_goal_data["status"] == "completed"
            assert float(linked_goal_data["current_amount"]) == pytest.approx(9650.0)

            goals_active_resp = client.get(f"{_BASE}/goals/", headers=hdrs, params={"status": "active"})
            assert goals_active_resp.status_code == 200
            active_goals = goals_active_resp.json()["data"]["items"]
            assert not any(g["name"] == "旅遊基金" for g in active_goals)

            goals_completed_resp = client.get(f"{_BASE}/goals/", headers=hdrs, params={"status": "completed"})
            assert goals_completed_resp.status_code == 200
            completed_goals = goals_completed_resp.json()["data"]["items"]
            linked_goal = next(g for g in completed_goals if g["name"] == "旅遊基金")
            assert linked_goal["linked_account"] is not None
            assert linked_goal["linked_account"]["name"] == "活儲"
            assert float(linked_goal["current_amount"]) == pytest.approx(9650.0)
            assert linked_goal["status"] == "completed"

            dashboard_resp = client.get(f"{_BASE}/dashboard/", headers=hdrs)
            assert dashboard_resp.status_code == 200
            dashboard = dashboard_resp.json()["data"]
            assert isinstance(dashboard["recent_transactions"], list)
            assert len(dashboard["recent_transactions"]) >= 1
            assert dashboard["recent_transactions"][0]["account"]["name"] == "活儲"
            assert isinstance(dashboard["active_budgets"], list)
            assert len(dashboard["active_budgets"]) >= 1
            assert dashboard["active_budgets"][0]["budget"]["items"][0]["category"]["name"] == "餐飲"
            assert isinstance(dashboard["active_goals"], list)
            assert not any(g["name"] == "旅遊基金" for g in dashboard["active_goals"])

            missing_bind_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "虛擬儲蓄",
                    "target_amount": "3000.00",
                },
            )
            assert missing_bind_resp.status_code == 422
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_linked_goal_status_sync_given_balance_change_will_match_filters() -> None:
    """綁定帳戶目標：建立/更新時持久化 status，篩選與 dashboard 與 GET 一致。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_linked_goal_user",
                email="finance_linked_goal_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_linked_goal_user", password="password123")
            hdrs = auth_headers(token)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "儲蓄帳戶",
                    "account_type": "bank",
                    "initial_balance": "8000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "買車基金",
                    "target_amount": "5000.00",
                    "linked_account_id": account_id,
                },
            )
            assert goal_resp.status_code == 200
            goal_id = goal_resp.json()["data"]["id"]
            assert goal_resp.json()["data"]["status"] == "completed"

            completed_resp = client.get(f"{_BASE}/goals/", headers=hdrs, params={"status": "completed"})
            assert completed_resp.status_code == 200
            assert any(g["id"] == goal_id for g in completed_resp.json()["data"]["items"])

            patch_resp = client.patch(
                f"{_BASE}/goals/{goal_id}",
                headers=hdrs,
                json={"target_amount": "10000.00"},
            )
            assert patch_resp.status_code == 200
            assert patch_resp.json()["data"]["status"] == "active"

            active_resp = client.get(f"{_BASE}/goals/", headers=hdrs, params={"status": "active"})
            assert active_resp.status_code == 200
            assert any(g["id"] == goal_id for g in active_resp.json()["data"]["items"])

            dashboard_resp = client.get(f"{_BASE}/dashboard/", headers=hdrs)
            assert dashboard_resp.status_code == 200
            assert any(g["id"] == goal_id for g in dashboard_resp.json()["data"]["active_goals"])
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_archive_account_given_same_name_will_allow_recreate() -> None:
    """封存帳戶後可建立同名新帳戶。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    account_name = "封存測試信用卡"

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_archive_user",
                email="finance_archive_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_archive_user", password="password123")
            hdrs = auth_headers(token)

            create_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": account_name,
                    "account_type": "credit_card",
                    "initial_balance": "1000.00",
                },
            )
            assert create_resp.status_code == 200
            account_id = create_resp.json()["data"]["id"]
            assert create_resp.json()["data"]["account_nature"] == "liability"

            delete_resp = client.delete(f"{_BASE}/accounts/{account_id}", headers=hdrs)
            assert delete_resp.status_code == 200

            recreate_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": account_name,
                    "account_type": "credit_card",
                    "initial_balance": "2000.00",
                },
            )
            assert recreate_resp.status_code == 200
            assert recreate_resp.json()["data"]["id"] != account_id
            assert float(recreate_resp.json()["data"]["current_balance"]) == pytest.approx(2000.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_account_given_top_level_with_target_will_transfer_then_archive() -> None:
    """頂層帳戶指定轉入後封存，餘額應先轉入目標帳戶。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_account_user",
                email="finance_close_account_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_account_user", password="password123")
            hdrs = auth_headers(token)

            source_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "舊帳戶", "account_type": "bank", "initial_balance": "3000.00"},
            )
            assert source_resp.status_code == 200
            source_id = source_resp.json()["data"]["id"]

            target_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "主帳戶", "account_type": "bank", "initial_balance": "1000.00"},
            )
            assert target_resp.status_code == 200
            target_id = target_resp.json()["data"]["id"]

            close_resp = client.post(
                f"{_BASE}/accounts/{source_id}/close",
                headers=hdrs,
                json={"transfer_to_account_id": target_id},
            )
            assert close_resp.status_code == 200

            source_get = client.get(f"{_BASE}/accounts/{source_id}", headers=hdrs)
            assert source_get.status_code == 404

            target_get = client.get(f"{_BASE}/accounts/{target_id}", headers=hdrs)
            assert target_get.status_code == 200
            assert float(target_get.json()["data"]["current_balance"]) == pytest.approx(4000.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_account_given_top_level_balance_without_target_will_archive() -> None:
    """頂層帳戶有餘額且不指定轉入時，可直接封存。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_direct_user",
                email="finance_close_direct_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_direct_user", password="password123")
            hdrs = auth_headers(token)

            source_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "建錯帳", "account_type": "bank", "initial_balance": "2500.00"},
            )
            assert source_resp.status_code == 200
            source_id = source_resp.json()["data"]["id"]

            close_resp = client.post(
                f"{_BASE}/accounts/{source_id}/close",
                headers=hdrs,
                json={},
            )
            assert close_resp.status_code == 200

            source_get = client.get(f"{_BASE}/accounts/{source_id}", headers=hdrs)
            assert source_get.status_code == 404
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_account_given_linked_active_goal_will_hide_goal_from_dashboard() -> None:
    """M-R3-05：封存帳戶時連動 soft delete 綁定的 active Goal。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_goal_active_user",
                email="finance_close_goal_active_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_goal_active_user", password="password123")
            hdrs = auth_headers(token)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "旅遊專戶", "account_type": "bank", "initial_balance": "1000.00"},
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "出國基金",
                    "target_amount": "5000.00",
                    "linked_account_id": account_id,
                },
            )
            assert goal_resp.status_code == 200
            goal_id = goal_resp.json()["data"]["id"]
            assert goal_resp.json()["data"]["status"] == "active"

            dashboard_before = client.get(f"{_BASE}/dashboard/", headers=hdrs)
            assert dashboard_before.status_code == 200
            assert any(g["id"] == goal_id for g in dashboard_before.json()["data"]["active_goals"])

            close_resp = client.post(
                f"{_BASE}/accounts/{account_id}/close",
                headers=hdrs,
                json={},
            )
            assert close_resp.status_code == 200

            dashboard_after = client.get(f"{_BASE}/dashboard/", headers=hdrs)
            assert dashboard_after.status_code == 200
            assert not any(g["id"] == goal_id for g in dashboard_after.json()["data"]["active_goals"])

            goals_resp = client.get(f"{_BASE}/goals/", headers=hdrs, params={"status": "active"})
            assert goals_resp.status_code == 200
            assert not any(g["id"] == goal_id for g in goals_resp.json()["data"]["items"])

            goal_get = client.get(f"{_BASE}/goals/{goal_id}", headers=hdrs)
            assert goal_get.status_code == 404
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_account_given_linked_completed_goal_will_soft_delete_goal() -> None:
    """M-R3-05：封存帳戶時連動 soft delete 綁定的 completed Goal。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_goal_completed_user",
                email="finance_close_goal_completed_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_goal_completed_user", password="password123")
            hdrs = auth_headers(token)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "已達標專戶", "account_type": "bank", "initial_balance": "10000.00"},
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "已達標基金",
                    "target_amount": "5000.00",
                    "linked_account_id": account_id,
                },
            )
            assert goal_resp.status_code == 200
            goal_id = goal_resp.json()["data"]["id"]
            assert goal_resp.json()["data"]["status"] == "completed"

            completed_before = client.get(f"{_BASE}/goals/", headers=hdrs, params={"status": "completed"})
            assert completed_before.status_code == 200
            assert any(g["id"] == goal_id for g in completed_before.json()["data"]["items"])

            close_resp = client.post(
                f"{_BASE}/accounts/{account_id}/close",
                headers=hdrs,
                json={},
            )
            assert close_resp.status_code == 200

            completed_after = client.get(f"{_BASE}/goals/", headers=hdrs, params={"status": "completed"})
            assert completed_after.status_code == 200
            assert not any(g["id"] == goal_id for g in completed_after.json()["data"]["items"])

            patch_resp = client.patch(
                f"{_BASE}/goals/{goal_id}",
                headers=hdrs,
                json={"name": "不應成功"},
            )
            assert patch_resp.status_code == 404
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_child_account_given_balance_will_auto_transfer_to_parent() -> None:
    """子帳封存時餘額自動轉回母帳。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_child_user",
                email="finance_close_child_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_child_user", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "5000.00"},
            )
            assert parent_resp.status_code == 200
            parent_id = parent_resp.json()["data"]["id"]

            child_id = _create_child_account(client, hdrs, parent_id=parent_id, name="旅遊子帳")
            _transfer_parent_to_child(client, hdrs, parent_id=parent_id, child_id=child_id, amount="2000")

            close_resp = client.post(
                f"{_BASE}/accounts/{child_id}/close",
                headers=hdrs,
                json={},
            )
            assert close_resp.status_code == 200

            child_get = client.get(f"{_BASE}/accounts/{child_id}", headers=hdrs)
            assert child_get.status_code == 404

            parent_get = client.get(f"{_BASE}/accounts/{parent_id}", headers=hdrs)
            assert parent_get.status_code == 200
            assert float(parent_get.json()["data"]["current_balance"]) == pytest.approx(5000.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_parent_account_given_active_child_will_reject() -> None:
    """仍有未封存子帳的父帳不可封存。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_parent_reject",
                email="finance_close_parent_reject@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_parent_reject", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "父帳", "account_type": "bank", "initial_balance": "1000.00"},
            )
            assert parent_resp.status_code == 200
            parent_id = parent_resp.json()["data"]["id"]
            _create_child_account(client, hdrs, parent_id=parent_id, name="子帳")

            close_resp = client.post(
                f"{_BASE}/accounts/{parent_id}/close",
                headers=hdrs,
                json={},
            )
            assert close_resp.status_code == 400
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_parent_account_given_balance_active_child_and_transfer_will_reject_without_side_effects() -> None:
    """H-R3-02：父帳有餘額、有子帳且指定轉入時須拒絕，且不得先轉帳再失敗。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_h_r3_02",
                email="finance_close_h_r3_02@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_h_r3_02", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "父帳", "account_type": "bank", "initial_balance": "1000.00"},
            )
            assert parent_resp.status_code == 200
            parent_id = parent_resp.json()["data"]["id"]
            parent_balance_before = float(parent_resp.json()["data"]["current_balance"])

            target_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "主帳戶", "account_type": "bank", "initial_balance": "500.00"},
            )
            assert target_resp.status_code == 200
            target_id = target_resp.json()["data"]["id"]
            target_balance_before = float(target_resp.json()["data"]["current_balance"])

            _create_child_account(client, hdrs, parent_id=parent_id, name="子帳")

            close_resp = client.post(
                f"{_BASE}/accounts/{parent_id}/close",
                headers=hdrs,
                json={"transfer_to_account_id": target_id},
            )
            assert close_resp.status_code == 400

            parent_get = client.get(f"{_BASE}/accounts/{parent_id}", headers=hdrs)
            assert parent_get.status_code == 200
            assert float(parent_get.json()["data"]["current_balance"]) == pytest.approx(parent_balance_before)

            target_get = client.get(f"{_BASE}/accounts/{target_id}", headers=hdrs)
            assert target_get.status_code == 200
            assert float(target_get.json()["data"]["current_balance"]) == pytest.approx(target_balance_before)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_liability_given_transfer_to_asset_will_reject_without_side_effects() -> None:
    """H-R3-03：負債封存不可轉入資產帳戶，且不得有 side effect。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_h_r3_03_asset",
                email="finance_close_h_r3_03_asset@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_h_r3_03_asset", password="password123")
            hdrs = auth_headers(token)

            bank_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "5000.00"},
            )
            assert bank_resp.status_code == 200
            bank_id = bank_resp.json()["data"]["id"]
            bank_balance_before = float(bank_resp.json()["data"]["current_balance"])

            cc_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "測試信用卡", "account_type": "credit_card", "initial_balance": "1000.00"},
            )
            assert cc_resp.status_code == 200
            cc_id = cc_resp.json()["data"]["id"]
            cc_balance_before = float(cc_resp.json()["data"]["current_balance"])

            close_resp = client.post(
                f"{_BASE}/accounts/{cc_id}/close",
                headers=hdrs,
                json={"transfer_to_account_id": bank_id},
            )
            assert close_resp.status_code == 400

            cc_get = client.get(f"{_BASE}/accounts/{cc_id}", headers=hdrs)
            assert cc_get.status_code == 200
            assert float(cc_get.json()["data"]["current_balance"]) == pytest.approx(cc_balance_before)

            bank_get = client.get(f"{_BASE}/accounts/{bank_id}", headers=hdrs)
            assert bank_get.status_code == 200
            assert float(bank_get.json()["data"]["current_balance"]) == pytest.approx(bank_balance_before)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_close_liability_given_transfer_to_liability_will_merge_then_archive() -> None:
    """H-R3-03：負債封存合併至另一負債帳戶，欠款應移轉後再封存。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_close_h_r3_03_merge",
                email="finance_close_h_r3_03_merge@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_close_h_r3_03_merge", password="password123")
            hdrs = auth_headers(token)

            loan_a_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "舊貸款", "account_type": "loan", "initial_balance": "1000.00"},
            )
            assert loan_a_resp.status_code == 200
            loan_a_id = loan_a_resp.json()["data"]["id"]

            loan_b_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "主貸款", "account_type": "loan", "initial_balance": "5000.00"},
            )
            assert loan_b_resp.status_code == 200
            loan_b_id = loan_b_resp.json()["data"]["id"]

            close_resp = client.post(
                f"{_BASE}/accounts/{loan_a_id}/close",
                headers=hdrs,
                json={"transfer_to_account_id": loan_b_id},
            )
            assert close_resp.status_code == 200

            loan_a_get = client.get(f"{_BASE}/accounts/{loan_a_id}", headers=hdrs)
            assert loan_a_get.status_code == 404

            loan_b_get = client.get(f"{_BASE}/accounts/{loan_b_id}", headers=hdrs)
            assert loan_b_get.status_code == 200
            assert float(loan_b_get.json()["data"]["current_balance"]) == pytest.approx(6000.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_credit_card_expense_given_liability_will_increase_balance() -> None:
    """信用卡刷卡後欠款應增加。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_cc_user",
                email="finance_cc_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_cc_user", password="password123")
            hdrs = auth_headers(token)
            category_id = _find_expense_category_id(client, hdrs)

            cc_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "測試信用卡",
                    "account_type": "credit_card",
                    "initial_balance": "3000.00",
                },
            )
            assert cc_resp.status_code == 200
            cc_id = cc_resp.json()["data"]["id"]

            tx_at = datetime(2026, 6, 20, 12, 0, 0, tzinfo=UTC).isoformat()
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": cc_id,
                    "category_id": category_id,
                    "transaction_type": "expense",
                    "amount": "500.00",
                    "transaction_at": tx_at,
                },
            )
            assert tx_resp.status_code == 200

            get_resp = client.get(f"{_BASE}/accounts/{cc_id}", headers=hdrs)
            assert get_resp.status_code == 200
            assert float(get_resp.json()["data"]["current_balance"]) == pytest.approx(3500.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_transfer_given_amount_exceeds_credit_card_debt_will_reject() -> None:
    """銀行轉帳繳卡金額超過欠款時應拒絕，信用卡餘額不變。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_overpay_user",
                email="finance_overpay_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_overpay_user", password="password123")
            hdrs = auth_headers(token)

            bank_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert bank_resp.status_code == 200
            bank_id = bank_resp.json()["data"]["id"]

            cc_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "測試信用卡",
                    "account_type": "credit_card",
                    "initial_balance": "1000.00",
                },
            )
            assert cc_resp.status_code == 200
            cc_id = cc_resp.json()["data"]["id"]

            tx_at = datetime(2026, 6, 21, 12, 0, 0, tzinfo=UTC).isoformat()
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": bank_id,
                    "transfer_account_id": cc_id,
                    "transaction_type": "transfer",
                    "amount": "1500.00",
                    "transaction_at": tx_at,
                },
            )
            assert tx_resp.status_code == 400

            get_resp = client.get(f"{_BASE}/accounts/{cc_id}", headers=hdrs)
            assert get_resp.status_code == 200
            assert float(get_resp.json()["data"]["current_balance"]) == pytest.approx(1000.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_create_account_given_negative_initial_balance_will_return_422() -> None:
    """負的 initial_balance 應被 schema 拒絕。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_neg_balance_user",
                email="finance_neg_balance_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_neg_balance_user", password="password123")
            hdrs = auth_headers(token)

            resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "非法帳戶",
                    "account_type": "bank",
                    "initial_balance": "-100.00",
                },
            )
            assert resp.status_code == 422
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_expense_with_foreign_transfer_account_id_will_strip_and_not_leak() -> None:
    """H-07：expense 帶他人 transfer_account_id 應清欄，不回傳他人帳戶摘要。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_h07_user_a",
                email="finance_h07_user_a@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )
        asyncio.run(
            seed_user_with_module(
                username="finance_h07_user_b",
                email="finance_h07_user_b@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token_b = login(client, username="finance_h07_user_b", password="password123")
            hdrs_b = auth_headers(token_b)
            victim_account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs_b,
                json={
                    "name": "小華私房錢",
                    "account_type": "cash",
                    "initial_balance": "5000.00",
                },
            )
            assert victim_account_resp.status_code == 200
            victim_account_id = victim_account_resp.json()["data"]["id"]

            token_a = login(client, username="finance_h07_user_a", password="password123")
            hdrs_a = auth_headers(token_a)
            attacker_account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs_a,
                json={
                    "name": "小明薪資戶",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert attacker_account_resp.status_code == 200
            attacker_account_id = attacker_account_resp.json()["data"]["id"]
            category_id = _find_expense_category_id(client, hdrs_a)

            tx_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC).isoformat()
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs_a,
                json={
                    "account_id": attacker_account_id,
                    "category_id": category_id,
                    "transaction_type": "expense",
                    "amount": "100.00",
                    "transaction_at": tx_at,
                    "transfer_account_id": victim_account_id,
                },
            )
            assert tx_resp.status_code == 200
            tx_data = tx_resp.json()["data"]
            assert tx_data["transfer_account_id"] is None
            assert tx_data["transfer_account"] is None
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_transfer_without_target_account_will_return_422() -> None:
    """H-07：transfer 缺 transfer_account_id 應回 422。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_h07_transfer_user",
                email="finance_h07_transfer_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_h07_transfer_user", password="password123")
            hdrs = auth_headers(token)
            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲",
                    "account_type": "bank",
                    "initial_balance": "1000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]
            tx_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC).isoformat()
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "transaction_type": "transfer",
                    "amount": "100.00",
                    "transaction_at": tx_at,
                },
            )
            assert tx_resp.status_code == 422
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_soft_delete_goal_given_linked_account_will_hide_from_list() -> None:
    """H-08：軟刪 goal 後列表不可見。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_h08_user",
                email="finance_h08_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_h08_user", password="password123")
            hdrs = auth_headers(token)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "薪資戶",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]
            category_id = _find_expense_category_id(client, hdrs)

            goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "出國基金",
                    "target_amount": "50000.00",
                    "linked_account_id": account_id,
                },
            )
            assert goal_resp.status_code == 200
            goal_id = goal_resp.json()["data"]["id"]

            tx_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC).isoformat()
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": category_id,
                    "transaction_type": "expense",
                    "amount": "500.00",
                    "transaction_at": tx_at,
                },
            )
            assert tx_resp.status_code == 200
            tx_id = tx_resp.json()["data"]["id"]

            delete_resp = client.delete(f"{_BASE}/goals/{goal_id}", headers=hdrs)
            assert delete_resp.status_code == 200

            list_resp = client.get(f"{_BASE}/goals/", headers=hdrs)
            assert list_resp.status_code == 200
            goal_ids = {g["id"] for g in list_resp.json()["data"]["items"]}
            assert goal_id not in goal_ids

            get_resp = client.get(f"{_BASE}/goals/{goal_id}", headers=hdrs)
            assert get_resp.status_code == 404

            tx_get_resp = client.get(f"{_BASE}/transactions/{tx_id}", headers=hdrs)
            assert tx_get_resp.status_code == 200
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_credit_card_settings_given_foreign_payment_account_will_reject() -> None:
    """M-04：信用卡 default_payment_account_id 不可指向他人帳戶。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_m04_user_a",
                email="finance_m04_user_a@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )
        asyncio.run(
            seed_user_with_module(
                username="finance_m04_user_b",
                email="finance_m04_user_b@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token_b = login(client, username="finance_m04_user_b", password="password123")
            hdrs_b = auth_headers(token_b)
            victim_account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs_b,
                json={
                    "name": "小華薪資戶",
                    "account_type": "bank",
                    "initial_balance": "5000.00",
                },
            )
            assert victim_account_resp.status_code == 200
            victim_account_id = victim_account_resp.json()["data"]["id"]

            token_a = login(client, username="finance_m04_user_a", password="password123")
            hdrs_a = auth_headers(token_a)
            own_bank_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs_a,
                json={
                    "name": "小明薪資戶",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert own_bank_resp.status_code == 200
            own_bank_id = own_bank_resp.json()["data"]["id"]

            create_foreign_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs_a,
                json={
                    "name": "惡意信用卡",
                    "account_type": "credit_card",
                    "initial_balance": "0.00",
                    "credit_card_settings": {
                        "default_payment_account_id": victim_account_id,
                    },
                },
            )
            assert create_foreign_resp.status_code == 404

            cc_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs_a,
                json={
                    "name": "正常信用卡",
                    "account_type": "credit_card",
                    "initial_balance": "1000.00",
                },
            )
            assert cc_resp.status_code == 200
            cc_id = cc_resp.json()["data"]["id"]

            patch_foreign_resp = client.patch(
                f"{_BASE}/accounts/{cc_id}",
                headers=hdrs_a,
                json={
                    "credit_card_settings": {
                        "default_payment_account_id": victim_account_id,
                    },
                },
            )
            assert patch_foreign_resp.status_code == 404

            patch_self_resp = client.patch(
                f"{_BASE}/accounts/{cc_id}",
                headers=hdrs_a,
                json={
                    "credit_card_settings": {
                        "default_payment_account_id": cc_id,
                    },
                },
            )
            assert patch_self_resp.status_code == 400

            patch_own_resp = client.patch(
                f"{_BASE}/accounts/{cc_id}",
                headers=hdrs_a,
                json={
                    "credit_card_settings": {
                        "default_payment_account_id": own_bank_id,
                    },
                },
            )
            assert patch_own_resp.status_code == 200
            assert patch_own_resp.json()["data"]["credit_card_settings"]["default_payment_account_id"] == own_bank_id
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_transaction_category_type_mismatch_will_reject() -> None:
    """M-03：income/expense 須綁定對應 category_type。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_m03_user",
                email="finance_m03_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_m03_user", password="password123")
            hdrs = auth_headers(token)
            expense_category_id = _find_expense_category_id(client, hdrs)
            income_category_id = _find_income_category_id(client, hdrs)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            tx_at = datetime(2026, 7, 8, 12, 0, 0, tzinfo=UTC).isoformat()
            mismatch_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": income_category_id,
                    "transaction_type": "expense",
                    "amount": "100.00",
                    "transaction_at": tx_at,
                },
            )
            assert mismatch_resp.status_code == 400

            ok_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": expense_category_id,
                    "transaction_type": "expense",
                    "amount": "100.00",
                    "transaction_at": tx_at,
                },
            )
            assert ok_resp.status_code == 200
            tx_id = ok_resp.json()["data"]["id"]

            patch_mismatch_resp = client.patch(
                f"{_BASE}/transactions/{tx_id}",
                headers=hdrs,
                json={"category_id": income_category_id},
            )
            assert patch_mismatch_resp.status_code == 400

            budget_mismatch_resp = client.post(
                f"{_BASE}/budgets/",
                headers=hdrs,
                json={
                    "name": "錯誤預算",
                    "period_type": "monthly",
                    "billing_start_day": 1,
                    "items": [{"category_id": income_category_id, "limit_amount": "5000.00"}],
                },
            )
            assert budget_mismatch_resp.status_code == 400

            budget_ok_resp = client.post(
                f"{_BASE}/budgets/",
                headers=hdrs,
                json={
                    "name": "生活費",
                    "period_type": "monthly",
                    "billing_start_day": 1,
                    "items": [{"category_id": expense_category_id, "limit_amount": "5000.00"}],
                },
            )
            assert budget_ok_resp.status_code == 200
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_update_expense_given_explicit_null_category_will_return_422() -> None:
    """M-R3-03：PATCH explicit null category_id 應 422，且原分類不變。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_m_r3_03_user",
                email="finance_m_r3_03_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_m_r3_03_user", password="password123")
            hdrs = auth_headers(token)
            expense_category_id = _find_expense_category_id(client, hdrs)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            tx_at = datetime(2026, 7, 8, 12, 0, 0, tzinfo=UTC).isoformat()
            create_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": expense_category_id,
                    "transaction_type": "expense",
                    "amount": "100.00",
                    "transaction_at": tx_at,
                },
            )
            assert create_resp.status_code == 200
            tx_id = create_resp.json()["data"]["id"]
            assert create_resp.json()["data"]["category_id"] == expense_category_id

            patch_null_resp = client.patch(
                f"{_BASE}/transactions/{tx_id}",
                headers=hdrs,
                json={"category_id": None},
            )
            assert patch_null_resp.status_code == 422

            get_resp = client.get(f"{_BASE}/transactions/{tx_id}", headers=hdrs)
            assert get_resp.status_code == 200
            assert get_resp.json()["data"]["category_id"] == expense_category_id
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_transaction_list_given_inbound_transfer_will_include_in_destination_account_filter() -> None:
    """M-05：帳戶篩選應含 inbound transfer（transfer_account_id 匹配）。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_m05_user",
                email="finance_m05_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_m05_user", password="password123")
            hdrs = auth_headers(token)

            source_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲 A",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert source_resp.status_code == 200
            source_account_id = source_resp.json()["data"]["id"]

            dest_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲 B",
                    "account_type": "bank",
                    "initial_balance": "0.00",
                },
            )
            assert dest_resp.status_code == 200
            dest_account_id = dest_resp.json()["data"]["id"]

            other_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲 C",
                    "account_type": "bank",
                    "initial_balance": "0.00",
                },
            )
            assert other_resp.status_code == 200
            other_account_id = other_resp.json()["data"]["id"]

            tx_at = datetime(2026, 7, 8, 14, 0, 0, tzinfo=UTC).isoformat()
            transfer_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": source_account_id,
                    "transfer_account_id": dest_account_id,
                    "transaction_type": "transfer",
                    "amount": "500.00",
                    "transaction_at": tx_at,
                },
            )
            assert transfer_resp.status_code == 200
            transfer_id = transfer_resp.json()["data"]["id"]

            source_list_resp = client.get(
                f"{_BASE}/transactions/",
                headers=hdrs,
                params={"account_id": source_account_id},
            )
            assert source_list_resp.status_code == 200
            source_ids = [item["id"] for item in source_list_resp.json()["data"]["items"]]
            assert transfer_id in source_ids

            dest_list_resp = client.get(
                f"{_BASE}/transactions/",
                headers=hdrs,
                params={"account_id": dest_account_id},
            )
            assert dest_list_resp.status_code == 200
            dest_ids = [item["id"] for item in dest_list_resp.json()["data"]["items"]]
            assert transfer_id in dest_ids

            other_list_resp = client.get(
                f"{_BASE}/transactions/",
                headers=hdrs,
                params={"account_id": other_account_id},
            )
            assert other_list_resp.status_code == 200
            other_ids = [item["id"] for item in other_list_resp.json()["data"]["items"]]
            assert transfer_id not in other_ids
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_transaction_given_goal_id_will_reject_schema() -> None:
    """交易 API 不再接受 goal_id（僅 Linked Account 目標模式）。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_m10_user",
                email="finance_m10_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_m10_user", password="password123")
            hdrs = auth_headers(token)
            expense_category_id = _find_expense_category_id(client, hdrs)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "旅遊專戶",
                    "account_type": "bank",
                    "initial_balance": "50000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            linked_goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "出國",
                    "target_amount": "100000.00",
                    "linked_account_id": account_id,
                },
            )
            assert linked_goal_resp.status_code == 200
            linked_goal_id = linked_goal_resp.json()["data"]["id"]

            tx_at = datetime(2026, 7, 8, 15, 0, 0, tzinfo=UTC).isoformat()
            reject_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": expense_category_id,
                    "transaction_type": "expense",
                    "amount": "3000.00",
                    "transaction_at": tx_at,
                    "goal_id": linked_goal_id,
                },
            )
            assert reject_resp.status_code == 422
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_linked_goal_given_balance_drop_will_revert_to_active() -> None:
    """綁定帳戶目標：餘額跌破目標後 completed 應回到 active。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_m01_user",
                email="finance_m01_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_m01_user", password="password123")
            hdrs = auth_headers(token)
            expense_category_id = _find_expense_category_id(client, hdrs)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "薪資戶",
                    "account_type": "bank",
                    "initial_balance": "20000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "出國基金",
                    "target_amount": "5000.00",
                    "linked_account_id": account_id,
                },
            )
            assert goal_resp.status_code == 200
            goal_id = goal_resp.json()["data"]["id"]
            assert goal_resp.json()["data"]["status"] == "completed"

            tx_at = datetime(2026, 7, 8, 16, 0, 0, tzinfo=UTC).isoformat()
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": expense_category_id,
                    "transaction_type": "expense",
                    "amount": "16000.00",
                    "transaction_at": tx_at,
                },
            )
            assert tx_resp.status_code == 200
            tx_id = tx_resp.json()["data"]["id"]

            active_resp = client.get(f"{_BASE}/goals/{goal_id}", headers=hdrs)
            assert active_resp.status_code == 200
            assert active_resp.json()["data"]["status"] == "active"
            assert float(active_resp.json()["data"]["current_amount"]) == pytest.approx(4000.0)

            delete_resp = client.delete(f"{_BASE}/transactions/{tx_id}", headers=hdrs)
            assert delete_resp.status_code == 200

            completed_again = client.get(f"{_BASE}/goals/{goal_id}", headers=hdrs)
            assert completed_again.status_code == 200
            assert completed_again.json()["data"]["status"] == "completed"
            assert float(completed_again.json()["data"]["current_amount"]) == pytest.approx(20000.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_goal_create_given_parent_container_account_will_reject() -> None:
    """有子帳的父帳容器不可綁定目標。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_goal_parent_reject",
                email="finance_goal_parent_reject@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_goal_parent_reject", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "5000"},
            )
            parent_id = parent_resp.json()["data"]["id"]
            _create_child_account(client, hdrs, parent_id=parent_id, name="旅遊子帳")

            reject_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "錯誤綁定",
                    "target_amount": "1000.00",
                    "linked_account_id": parent_id,
                },
            )
            assert reject_resp.status_code == 400
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_goal_create_given_duplicate_active_on_account_will_conflict() -> None:
    """同一帳戶不可同時有兩個進行中目標。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_goal_dup_user",
                email="finance_goal_dup_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_goal_dup_user", password="password123")
            hdrs = auth_headers(token)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "儲蓄", "account_type": "bank", "initial_balance": "1000"},
            )
            account_id = account_resp.json()["data"]["id"]

            first_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "目標甲",
                    "target_amount": "5000.00",
                    "linked_account_id": account_id,
                },
            )
            assert first_resp.status_code == 200

            dup_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "目標乙",
                    "target_amount": "8000.00",
                    "linked_account_id": account_id,
                },
            )
            assert dup_resp.status_code == 409
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_goal_create_given_completed_on_account_will_conflict() -> None:
    """M-R3-01：帳戶已有 completed 目標時，不可再建立未封存目標。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_goal_completed_dup_user",
                email="finance_goal_completed_dup_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_goal_completed_dup_user", password="password123")
            hdrs = auth_headers(token)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "10000.00"},
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            first_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "旅遊基金",
                    "target_amount": "10000.00",
                    "linked_account_id": account_id,
                },
            )
            assert first_resp.status_code == 200
            assert first_resp.json()["data"]["status"] == "completed"

            second_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "買車基金",
                    "target_amount": "50000.00",
                    "linked_account_id": account_id,
                },
            )
            assert second_resp.status_code == 409
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_goal_update_given_move_to_account_with_completed_will_conflict() -> None:
    """M-R3-01：換綁到已有 completed 目標的帳戶應回 409。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_goal_move_conflict_user",
                email="finance_goal_move_conflict_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_goal_move_conflict_user", password="password123")
            hdrs = auth_headers(token)

            completed_account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "10000.00"},
            )
            assert completed_account_resp.status_code == 200
            completed_account_id = completed_account_resp.json()["data"]["id"]

            completed_goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "旅遊基金",
                    "target_amount": "10000.00",
                    "linked_account_id": completed_account_id,
                },
            )
            assert completed_goal_resp.status_code == 200
            assert completed_goal_resp.json()["data"]["status"] == "completed"

            other_account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "薪資戶", "account_type": "bank", "initial_balance": "3000.00"},
            )
            assert other_account_resp.status_code == 200
            other_account_id = other_account_resp.json()["data"]["id"]

            active_goal_resp = client.post(
                f"{_BASE}/goals/",
                headers=hdrs,
                json={
                    "name": "買車基金",
                    "target_amount": "50000.00",
                    "linked_account_id": other_account_id,
                },
            )
            assert active_goal_resp.status_code == 200
            active_goal_id = active_goal_resp.json()["data"]["id"]

            move_resp = client.patch(
                f"{_BASE}/goals/{active_goal_id}",
                headers=hdrs,
                json={"linked_account_id": completed_account_id},
            )
            assert move_resp.status_code == 409
    finally:
        asyncio.run(drop_schema())


async def _seed_legacy_dual_goals_scenario(*, user_id: int) -> int:
    """模擬升級前遺留：同帳戶同時存在 completed 與 active 目標。回傳 account_id。"""
    async with AsyncSessionLocal() as session:
        account_repo = FinanceAccountRepository(session)
        account = await account_repo.create(
            {
                "user_id": user_id,
                "name": "活儲",
                "account_type": "bank",
                "initial_balance": "10000.00",
                "current_balance": "10000.00",
                "client_uuid": uuid4(),
            }
        )
        goal_repo = FinanceGoalRepository(session)
        await goal_repo.create(
            {
                "user_id": user_id,
                "name": "旅遊基金",
                "target_amount": "10000.00",
                "current_amount": "10000.00",
                "linked_account_id": account.id,
                "status": "completed",
                "client_uuid": uuid4(),
            }
        )
        await goal_repo.create(
            {
                "user_id": user_id,
                "name": "買車基金",
                "target_amount": "50000.00",
                "current_amount": "10000.00",
                "linked_account_id": account.id,
                "status": "active",
                "client_uuid": uuid4(),
            }
        )
        await session.commit()
        account_id = account.id
    await engine.dispose()
    return account_id


@pytest.mark.integration
def test_transaction_given_legacy_two_goals_will_reject_not_500() -> None:
    """M-R3-01：legacy 雙目標狀態下，支出觸發 reactivation 應回 400 而非 500。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        user_id = asyncio.run(
            seed_user_with_module(
                username="finance_goal_legacy_sync_user",
                email="finance_goal_legacy_sync_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )
        account_id = asyncio.run(_seed_legacy_dual_goals_scenario(user_id=user_id))

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_goal_legacy_sync_user", password="password123")
            hdrs = auth_headers(token)

            expense_category_id = _find_expense_category_id(client, hdrs)
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": expense_category_id,
                    "transaction_type": "expense",
                    "amount": "500.00",
                    "transaction_at": datetime(2026, 7, 10, 8, 0, 0, tzinfo=UTC).isoformat(),
                },
            )
            assert tx_resp.status_code == 400
            assert tx_resp.status_code != 500
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_monthly_report_given_midnight_first_day_will_not_double_count() -> None:
    """M-R3-02：月初零點交易只計入當月，不重複計入前一月。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_month_boundary_user",
                email="finance_month_boundary_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_month_boundary_user", password="password123")
            hdrs = auth_headers(token)
            expense_category_id = _find_expense_category_id(client, hdrs)

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "10000.00"},
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            july_tail_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": expense_category_id,
                    "transaction_type": "expense",
                    "amount": "500.00",
                    "transaction_at": "2026-07-31T23:59:59+08:00",
                },
            )
            assert july_tail_resp.status_code == 200

            aug_midnight_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": expense_category_id,
                    "transaction_type": "expense",
                    "amount": "1000.00",
                    "transaction_at": "2026-08-01T00:00:00+08:00",
                },
            )
            assert aug_midnight_resp.status_code == 200

            july_report = client.get(
                f"{_BASE}/reports/monthly",
                headers=hdrs,
                params={"year": 2026, "month": 7},
            )
            assert july_report.status_code == 200
            assert float(july_report.json()["data"]["total_expense"]) == pytest.approx(500.0)

            aug_report = client.get(
                f"{_BASE}/reports/monthly",
                headers=hdrs,
                params={"year": 2026, "month": 8},
            )
            assert aug_report.status_code == 200
            assert float(aug_report.json()["data"]["total_expense"]) == pytest.approx(1000.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_budget_summary_given_parent_category_will_include_child_expenses() -> None:
    """M-02：父分類預算應匯總子分類支出。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_m02_user",
                email="finance_m02_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_m02_user", password="password123")
            hdrs = auth_headers(token)
            parent_category_id = _find_expense_category_id(client, hdrs)

            child_resp = client.post(
                f"{_BASE}/categories/",
                headers=hdrs,
                json={
                    "name": "早餐",
                    "category_type": "expense",
                    "parent_id": parent_category_id,
                },
            )
            assert child_resp.status_code == 200
            child_category_id = child_resp.json()["data"]["id"]

            budget_resp = client.post(
                f"{_BASE}/budgets/",
                headers=hdrs,
                json={
                    "name": "生活費",
                    "period_type": "monthly",
                    "billing_start_day": 1,
                    "items": [{"category_id": parent_category_id, "limit_amount": "5000.00"}],
                },
            )
            assert budget_resp.status_code == 200
            budget_id = budget_resp.json()["data"]["id"]

            account_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={
                    "name": "活儲",
                    "account_type": "bank",
                    "initial_balance": "10000.00",
                },
            )
            assert account_resp.status_code == 200
            account_id = account_resp.json()["data"]["id"]

            tx_at = datetime(2026, 7, 8, 17, 0, 0, tzinfo=UTC).isoformat()
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": account_id,
                    "category_id": child_category_id,
                    "transaction_type": "expense",
                    "amount": "800.00",
                    "transaction_at": tx_at,
                },
            )
            assert tx_resp.status_code == 200

            summary_resp = client.get(f"{_BASE}/budgets/{budget_id}/summary", headers=hdrs)
            assert summary_resp.status_code == 200
            summary = summary_resp.json()["data"]
            parent_item = next(item for item in summary["items"] if item["category_id"] == parent_category_id)
            assert float(parent_item["spent_amount"]) == pytest.approx(800.0)
            assert parent_item["is_over_budget"] is False
            assert float(summary["total_spent"]) == pytest.approx(800.0)
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_budget_given_parent_and_child_items_will_reject() -> None:
    """M-02：同一預算不可同時綁定父分類與其子分類。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_m02_overlap_user",
                email="finance_m02_overlap_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_m02_overlap_user", password="password123")
            hdrs = auth_headers(token)
            parent_category_id = _find_expense_category_id(client, hdrs)

            child_resp = client.post(
                f"{_BASE}/categories/",
                headers=hdrs,
                json={
                    "name": "早餐",
                    "category_type": "expense",
                    "parent_id": parent_category_id,
                },
            )
            assert child_resp.status_code == 200
            child_category_id = child_resp.json()["data"]["id"]

            overlap_resp = client.post(
                f"{_BASE}/budgets/",
                headers=hdrs,
                json={
                    "name": "重複預算",
                    "period_type": "monthly",
                    "billing_start_day": 1,
                    "items": [
                        {"category_id": parent_category_id, "limit_amount": "5000.00"},
                        {"category_id": child_category_id, "limit_amount": "1000.00"},
                    ],
                },
            )
            assert overlap_resp.status_code == 400
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_create_category_duplicate_root_name_will_reject() -> None:
    """M-13：同 user 頂層自訂分類不可重複名稱（409）。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_cat_dup_user",
                email="finance_cat_dup_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_cat_dup_user", password="password123")
            hdrs = auth_headers(token)

            payload = {"name": "我的副業", "category_type": "income"}
            first = client.post(f"{_BASE}/categories/", headers=hdrs, json=payload)
            assert first.status_code == 200

            second = client.post(f"{_BASE}/categories/", headers=hdrs, json=payload)
            assert second.status_code == 409
            assert "同層已存在" in second.json()["message"]
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_update_category_rename_duplicate_will_reject() -> None:
    """M-13：改名撞同層既有名稱時回 409。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_cat_rename_user",
                email="finance_cat_rename_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_cat_rename_user", password="password123")
            hdrs = auth_headers(token)

            first = client.post(
                f"{_BASE}/categories/",
                headers=hdrs,
                json={"name": "分類甲", "category_type": "expense"},
            )
            assert first.status_code == 200

            second = client.post(
                f"{_BASE}/categories/",
                headers=hdrs,
                json={"name": "分類乙", "category_type": "expense"},
            )
            assert second.status_code == 200
            second_id = second.json()["data"]["id"]

            rename_resp = client.patch(
                f"{_BASE}/categories/{second_id}",
                headers=hdrs,
                json={"name": "分類甲"},
            )
            assert rename_resp.status_code == 409
            assert "同層已存在" in rename_resp.json()["message"]
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_system_parent_children_given_other_user_child_will_not_leak() -> None:
    """H-R3-01：flat list 不得洩漏其他使用者的私人子分類；回應不含巢狀 children。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_h_r3_01_user_a",
                email="finance_h_r3_01_user_a@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )
        asyncio.run(
            seed_user_with_module(
                username="finance_h_r3_01_user_b",
                email="finance_h_r3_01_user_b@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token_a = login(client, username="finance_h_r3_01_user_a", password="password123")
            hdrs_a = auth_headers(token_a)
            parent_id = _find_expense_category_id(client, hdrs_a)

            child_resp = client.post(
                f"{_BASE}/categories/",
                headers=hdrs_a,
                json={
                    "name": "秘密外食",
                    "category_type": "expense",
                    "parent_id": parent_id,
                },
            )
            assert child_resp.status_code == 200
            child_id = child_resp.json()["data"]["id"]
            assert "children" not in child_resp.json()["data"]

            list_a_resp = client.get(
                f"{_BASE}/categories/",
                headers=hdrs_a,
                params={"category_type": "expense", "per_page": 100},
            )
            assert list_a_resp.status_code == 200
            items_a = list_a_resp.json()["data"]["items"]
            child_row_a = next(c for c in items_a if c["id"] == child_id)
            assert child_row_a["parent_id"] == parent_id
            assert all("children" not in item for item in items_a)

            get_a_resp = client.get(f"{_BASE}/categories/{parent_id}", headers=hdrs_a)
            assert get_a_resp.status_code == 200
            assert "children" not in get_a_resp.json()["data"]

            client.cookies.clear()
            token_b = login(client, username="finance_h_r3_01_user_b", password="password123")
            hdrs_b = auth_headers(token_b)

            list_resp = client.get(
                f"{_BASE}/categories/",
                headers=hdrs_b,
                params={"category_type": "expense", "per_page": 100},
            )
            assert list_resp.status_code == 200
            items_b = list_resp.json()["data"]["items"]
            item_ids_b = {c["id"] for c in items_b}
            assert child_id not in item_ids_b
            assert not any(c["name"] == "秘密外食" for c in items_b)
            parent_item = next(c for c in items_b if c["id"] == parent_id)
            assert "children" not in parent_item

            get_resp = client.get(f"{_BASE}/categories/{parent_id}", headers=hdrs_b)
            assert get_resp.status_code == 200
            assert "children" not in get_resp.json()["data"]

            client.cookies.clear()
            list_a_after_b_resp = client.get(
                f"{_BASE}/categories/",
                headers=hdrs_a,
                params={"category_type": "expense", "per_page": 100},
            )
            assert list_a_after_b_resp.status_code == 200
            items_a_after_b = list_a_after_b_resp.json()["data"]["items"]
            assert child_id in {c["id"] for c in items_a_after_b}
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_account_hierarchy_given_parent_and_children_will_family_balance() -> None:
    """子帳戶：父帳自留餘額 + 子帳加總 = family_balance；戶內總額守恆。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_subacct_user",
                email="finance_subacct_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_subacct_user", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "玉山活儲", "account_type": "bank", "initial_balance": "7000"},
            )
            assert parent_resp.status_code == 200
            parent_id = parent_resp.json()["data"]["id"]

            child_a_id = _create_child_account(client, hdrs, parent_id=parent_id, name="旅遊")
            _transfer_parent_to_child(client, hdrs, parent_id=parent_id, child_id=child_a_id, amount="3000")

            child_b_id = _create_child_account(client, hdrs, parent_id=parent_id, name="生活")
            _transfer_parent_to_child(client, hdrs, parent_id=parent_id, child_id=child_b_id, amount="2000")

            parent_get = client.get(f"{_BASE}/accounts/{parent_id}", headers=hdrs)
            assert parent_get.status_code == 200
            parent_data = parent_get.json()["data"]
            assert parent_data["is_leaf"] is False
            assert len(parent_data["children"]) == 2
            assert float(parent_data["current_balance"]) == 2000.0
            assert float(parent_data["children_balance_sum"]) == 5000.0
            assert float(parent_data["family_balance"]) == 7000.0

            expense_category_id = _find_expense_category_id(client, hdrs)
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": child_a_id,
                    "transaction_type": "expense",
                    "amount": "500.00",
                    "category_id": expense_category_id,
                    "transaction_at": "2026-07-08T12:00:00+00:00",
                },
            )
            assert tx_resp.status_code == 200

            parent_after = client.get(f"{_BASE}/accounts/{parent_id}", headers=hdrs).json()["data"]
            assert float(parent_after["current_balance"]) == 2000.0
            assert float(parent_after["family_balance"]) == 6500.0
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_expense_on_parent_with_children_will_succeed() -> None:
    """有子帳的父帳仍可記帳（未分配池）。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_parent_bookable",
                email="finance_parent_bookable@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_parent_bookable", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "5000"},
            )
            parent_id = parent_resp.json()["data"]["id"]

            child_id = _create_child_account(client, hdrs, parent_id=parent_id, name="子帳")
            _transfer_parent_to_child(client, hdrs, parent_id=parent_id, child_id=child_id, amount="1000")

            expense_category_id = _find_expense_category_id(client, hdrs)
            tx_resp = client.post(
                f"{_BASE}/transactions/",
                headers=hdrs,
                json={
                    "account_id": parent_id,
                    "transaction_type": "expense",
                    "amount": "100.00",
                    "category_id": expense_category_id,
                    "transaction_at": "2026-07-08T12:00:00+00:00",
                },
            )
            assert tx_resp.status_code == 200

            parent_after = client.get(f"{_BASE}/accounts/{parent_id}", headers=hdrs).json()["data"]
            assert float(parent_after["current_balance"]) == 3900.0
            assert float(parent_after["family_balance"]) == 4900.0
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_dashboard_net_worth_given_parent_children_will_use_family_balance() -> None:
    """Dashboard 淨資產以頂層 family_balance 計，子帳不重複加總。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_nw_subacct",
                email="finance_nw_subacct@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_nw_subacct", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "父", "account_type": "bank", "initial_balance": "7000"},
            )
            parent_id = parent_resp.json()["data"]["id"]

            child_a_id = _create_child_account(client, hdrs, parent_id=parent_id, name="a1")
            _transfer_parent_to_child(client, hdrs, parent_id=parent_id, child_id=child_a_id, amount="3000")
            child_b_id = _create_child_account(client, hdrs, parent_id=parent_id, name="a2")
            _transfer_parent_to_child(client, hdrs, parent_id=parent_id, child_id=child_b_id, amount="2000")

            dash = client.get(f"{_BASE}/dashboard/", headers=hdrs)
            assert dash.status_code == 200
            assert float(dash.json()["data"]["net_worth"]) == 7000.0
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_partition_account_given_allocate_will_create_child_and_transfer() -> None:
    """原子分割：建子帳並撥款後父／子餘額正確。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_partition_ok",
                email="finance_partition_ok@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_partition_ok", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "5000"},
            )
            assert parent_resp.status_code == 200
            parent_id = parent_resp.json()["data"]["id"]

            part_resp = client.post(
                f"{_BASE}/accounts/{parent_id}/partition",
                headers=hdrs,
                json={"name": "旅遊基金", "allocate_amount": "2000"},
            )
            assert part_resp.status_code == 200
            child = part_resp.json()["data"]
            assert child["parent_id"] == parent_id
            assert float(child["current_balance"]) == 2000.0
            assert float(child["initial_balance"]) == 0.0

            parent_get = client.get(f"{_BASE}/accounts/{parent_id}", headers=hdrs)
            assert parent_get.status_code == 200
            parent_data = parent_get.json()["data"]
            assert float(parent_data["current_balance"]) == 3000.0
            assert float(parent_data["family_balance"]) == 5000.0
            assert parent_data["is_leaf"] is False
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_partition_account_given_over_allocate_will_reject_without_child() -> None:
    """原子分割：撥款超過父餘額時失敗，且不留下子帳（同名可再建）。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_partition_over",
                email="finance_partition_over@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_partition_over", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "1000"},
            )
            assert parent_resp.status_code == 200
            parent_id = parent_resp.json()["data"]["id"]

            fail_resp = client.post(
                f"{_BASE}/accounts/{parent_id}/partition",
                headers=hdrs,
                json={"name": "超額子帳", "allocate_amount": "5000"},
            )
            assert fail_resp.status_code == 400

            list_resp = client.get(f"{_BASE}/accounts/", headers=hdrs, params={"per_page": 100})
            assert list_resp.status_code == 200
            names = [a["name"] for a in list_resp.json()["data"]["items"]]
            assert "超額子帳" not in names

            retry_resp = client.post(
                f"{_BASE}/accounts/{parent_id}/partition",
                headers=hdrs,
                json={"name": "超額子帳"},
            )
            assert retry_resp.status_code == 200
            assert float(retry_resp.json()["data"]["current_balance"]) == 0.0
    finally:
        asyncio.run(drop_schema())


@pytest.mark.integration
def test_partition_account_given_no_allocate_will_create_empty_child() -> None:
    """原子分割：未撥款時只建空子帳。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="finance_partition_empty",
                email="finance_partition_empty@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="finance_partition_empty", password="password123")
            hdrs = auth_headers(token)

            parent_resp = client.post(
                f"{_BASE}/accounts/",
                headers=hdrs,
                json={"name": "活儲", "account_type": "bank", "initial_balance": "3000"},
            )
            assert parent_resp.status_code == 200
            parent_id = parent_resp.json()["data"]["id"]

            part_resp = client.post(
                f"{_BASE}/accounts/{parent_id}/partition",
                headers=hdrs,
                json={"name": "空子帳", "note": "僅建立"},
            )
            assert part_resp.status_code == 200
            child = part_resp.json()["data"]
            assert child["parent_id"] == parent_id
            assert float(child["current_balance"]) == 0.0
            assert child["note"] == "僅建立"

            parent_get = client.get(f"{_BASE}/accounts/{parent_id}", headers=hdrs)
            assert float(parent_get.json()["data"]["current_balance"]) == 3000.0
    finally:
        asyncio.run(drop_schema())
