from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/options"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.mark.parametrize(
    "path",
    [pytest.param(_BASE + "/", id="all-options"), pytest.param(_BASE + "/finance", id="finance-options")],
)
async def test_get_options_given_missing_credentials_will_return_authentication_error(
    async_client: AsyncClient,
    path: str,
) -> None:
    response = await async_client.get(path)

    assert response.status_code == 401
    assert response.json() == {
        "result": False,
        "code": "AUTH_FAILED",
        "message": "未提供認證 Cookie",
        "data": None,
    }


async def test_get_all_options_given_authenticated_user_without_modules_will_return_finance_options(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE + "/", headers=auth_headers(token))

    assert response.status_code == 200

    payload = response.json()
    assert payload["result"] is True
    assert payload["code"] == "SUCCESS"

    data = payload["data"]
    assert data["finance"] == _expected_finance_options()
    assert "vapid_public_key" in data["notification"]
    assert isinstance(data["notification"]["vapid_public_key"], (str, type(None)))


async def test_get_finance_options_given_authenticated_user_without_modules_will_return_finance_options(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE + "/finance", headers=auth_headers(token))

    assert response.status_code == 200
    assert response.json() == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
        "data": _expected_finance_options(),
    }


def _expected_finance_options() -> dict[str, list[str]]:
    return {
        "account_types": ["cash", "bank", "ewallet", "credit_card", "loan", "investment", "savings"],
        "account_natures": ["asset", "liability"],
        "category_types": ["income", "expense"],
        "transaction_types": ["income", "expense", "transfer", "adjustment_add", "adjustment_sub"],
        "budget_period_types": ["monthly", "yearly"],
        "goal_statuses": ["active", "completed", "archived"],
    }


def _expected_notification_options() -> dict[str, str | None]:
    return {
        "vapid_public_key": None,  # 依實際預期回傳值填充（例如 None 或測試用 Key 字串）
    }


def _expected_app_options() -> dict[str, Any]:
    return {
        "finance": _expected_finance_options(),
        "notification": _expected_notification_options(),
    }
