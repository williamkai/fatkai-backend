from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import settings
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """未設定 VAPID 公鑰（.env.test 有設，這裡明確清除）時 notification.vapid_public_key 固定為 null。"""
    monkeypatch.setattr(settings.VAPID, "public_key", None)
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE + "/", headers=auth_headers(token))

    assert response.status_code == 200
    assert response.json() == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
        "data": _expected_app_options(),
    }


async def test_get_all_options_given_vapid_public_key_configured_will_return_key_string(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-113：設定 VAPID 公鑰時回字串；未設定時（預設）固定為 null，前端視為推播未啟用。"""
    monkeypatch.setattr(settings.VAPID, "public_key", "test-vapid-public-key")
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE + "/", headers=auth_headers(token))

    assert response.status_code == 200
    assert response.json()["data"]["notification"] == {"vapid_public_key": "test-vapid-public-key"}


@pytest.mark.parametrize(
    ("path", "data_ref"),
    [(_BASE + "/", "AppOptionsRead"), (_BASE + "/finance", "FinanceOptionsRead")],
)
async def test_options_openapi_given_routes_will_declare_401_and_envelope_200_schema(
    async_client: AsyncClient,
    path: str,
    data_ref: str,
) -> None:
    """R-113：options 兩個 operation 只宣告 401（加上共通 500／503），200 response 帶完整 envelope schema。"""
    schema = (await async_client.get("/openapi.json")).json()
    operation = schema["paths"][path]["get"]
    responses = operation["responses"]
    envelope_ref = responses["200"]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]
    envelope = schema["components"]["schemas"][envelope_ref]

    assert set(responses) == {"200", "401", "500", "503"}
    assert {"result", "code", "message", "data"} <= set(envelope["properties"])
    assert data_ref in str(envelope["properties"]["data"])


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
        "vapid_public_key": None,
    }


def _expected_app_options() -> dict[str, Any]:
    return {
        "finance": _expected_finance_options(),
        "notification": _expected_notification_options(),
        "nutrition": _expected_nutrition_options(),
    }


def _expected_nutrition_options() -> dict[str, Any]:
    return {
        "vendor_channels": [
            {"value": "convenience_store", "label": "超商"},
            {"value": "supermarket", "label": "超市／量販"},
            {"value": "restaurant", "label": "餐廳"},
            {"value": "street_food", "label": "小吃／夜市"},
            {"value": "home_cooked", "label": "自家煮"},
            {"value": "other", "label": "其他"},
        ],
        "allergens": [
            {"value": "milk", "label": "牛奶、羊奶及其製品"},
            {"value": "egg", "label": "蛋類及其製品"},
            {"value": "gluten", "label": "含麩質之穀物及其製品"},
            {"value": "soy", "label": "大豆及其製品"},
            {"value": "sesame", "label": "芝麻及其製品"},
            {"value": "nut_seed", "label": "堅果類、種子類及其製品"},
            {"value": "peanut", "label": "花生及其製品"},
            {"value": "fish", "label": "魚類及其製品"},
            {"value": "crustacean", "label": "甲殼類及其製品"},
            {"value": "mollusc", "label": "軟體動物類及其製品"},
            {"value": "mango", "label": "芒果及其製品"},
            {"value": "kiwi", "label": "奇異果及其製品"},
            {"value": "sulfite", "label": "亞硫酸鹽類（二氧化硫殘留量每公斤十毫克以上）"},
        ],
    }
