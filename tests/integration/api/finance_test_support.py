from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from httpx import AsyncClient, Response

from app.core.exceptions import AppExceptionError
from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

FINANCE_BASE = "/v1/finance"
DEFAULT_TRANSACTION_AT = "2026-07-08T12:00:00+00:00"


class FinanceTestSetupError(AppExceptionError):
    """Finance API 測試的 arrange 或 transport 回應不符合預期。"""

    status_code = 500
    code = "FINANCE_TEST_SETUP_ERROR"
    message = "Finance API 測試前置失敗"


@dataclass(frozen=True, slots=True)
class FinanceApi:
    client: AsyncClient
    headers: dict[str, str]
    user_id: int

    async def get(
        self,
        path: str,
        *,
        params: Mapping[str, str | int | bool] | None = None,
    ) -> Response:
        return await self.client.get(FINANCE_BASE + path, headers=self.headers, params=params)

    async def post(self, path: str, *, json: Mapping[str, object]) -> Response:
        return await self.client.post(FINANCE_BASE + path, headers=self.headers, json=json)

    async def patch(self, path: str, *, json: Mapping[str, object]) -> Response:
        return await self.client.patch(FINANCE_BASE + path, headers=self.headers, json=json)

    async def delete(self, path: str) -> Response:
        return await self.client.delete(FINANCE_BASE + path, headers=self.headers)


async def create_finance_api(client: AsyncClient, factory: ApiUserFactory) -> FinanceApi:
    credentials = await factory.create(module_codes=frozenset({ModuleCode.FINANCE}))
    token = await async_login(client, credentials)
    return FinanceApi(client=client, headers=auth_headers(token), user_id=credentials.user_id)


def response_object(response: Response) -> dict[str, Any]:
    """解析成功 envelope；僅供 arrange 與 transport，不包含 domain assertion。"""
    if response.status_code != 200:
        raise FinanceTestSetupError(f"Finance arrange API 失敗：status={response.status_code}, body={response.text}")
    try:
        body = response.json()
    except ValueError as e:
        raise FinanceTestSetupError("Finance arrange API 未回傳有效 JSON") from e
    if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
        raise FinanceTestSetupError("Finance arrange API 未回傳 object data")
    return body["data"]


def response_items(response: Response) -> list[dict[str, Any]]:
    data = response_object(response)
    items = data.get("items")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise FinanceTestSetupError("Finance arrange API 未回傳 items list")
    return items


def resource_id(data: Mapping[str, object]) -> int:
    value = data.get("id")
    if not isinstance(value, int):
        raise FinanceTestSetupError("Finance arrange API 未回傳整數 id")
    return value


async def create_account(
    api: FinanceApi,
    *,
    name: str,
    account_type: str = "bank",
    initial_balance: str = "0.00",
    parent_id: int | None = None,
    note: str | None = None,
    credit_card_settings: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    payload: dict[str, object] = {
        "name": name,
        "account_type": account_type,
        "initial_balance": initial_balance,
    }
    if parent_id is not None:
        payload["parent_id"] = parent_id
    if note is not None:
        payload["note"] = note
    if credit_card_settings is not None:
        payload["credit_card_settings"] = dict(credit_card_settings)
    return response_object(await api.post("/accounts/", json=payload))


async def create_child_account(api: FinanceApi, *, parent_id: int, name: str) -> dict[str, Any]:
    return await create_account(
        api,
        name=name,
        account_type="bank",
        initial_balance="0",
        parent_id=parent_id,
    )


async def get_account(api: FinanceApi, account_id: int) -> dict[str, Any]:
    return response_object(await api.get(f"/accounts/{account_id}"))


async def create_transaction(
    api: FinanceApi,
    *,
    account_id: int,
    transaction_type: str,
    amount: str,
    transaction_at: str = DEFAULT_TRANSACTION_AT,
    category_id: int | None = None,
    transfer_account_id: int | None = None,
    merchant: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, object] = {
        "account_id": account_id,
        "transaction_type": transaction_type,
        "amount": amount,
        "transaction_at": transaction_at,
    }
    if category_id is not None:
        payload["category_id"] = category_id
    if transfer_account_id is not None:
        payload["transfer_account_id"] = transfer_account_id
    if merchant is not None:
        payload["merchant"] = merchant
    return response_object(await api.post("/transactions/", json=payload))


async def transfer(api: FinanceApi, *, source_id: int, target_id: int, amount: str) -> dict[str, Any]:
    return await create_transaction(
        api,
        account_id=source_id,
        transfer_account_id=target_id,
        transaction_type="transfer",
        amount=amount,
    )


async def find_category_id(api: FinanceApi, *, category_type: str, name: str) -> int:
    items = response_items(
        await api.get(
            "/categories/",
            params={"category_type": category_type, "per_page": 100},
        )
    )
    match = next((item for item in items if item.get("name") == name), None)
    if match is None:
        raise FinanceTestSetupError(f"Finance bootstrap 缺少「{name}」分類")
    return resource_id(match)


async def expense_category_id(api: FinanceApi) -> int:
    return await find_category_id(api, category_type="expense", name="餐飲")


async def income_category_id(api: FinanceApi) -> int:
    return await find_category_id(api, category_type="income", name="薪資收入")


async def create_goal(
    api: FinanceApi,
    *,
    account_id: int,
    name: str,
    target_amount: str,
) -> dict[str, Any]:
    return response_object(
        await api.post(
            "/goals/",
            json={
                "name": name,
                "target_amount": target_amount,
                "linked_account_id": account_id,
            },
        )
    )


async def create_category(
    api: FinanceApi,
    *,
    name: str,
    category_type: str,
    parent_id: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, object] = {"name": name, "category_type": category_type}
    if parent_id is not None:
        payload["parent_id"] = parent_id
    return response_object(await api.post("/categories/", json=payload))


async def create_budget(
    api: FinanceApi,
    *,
    name: str,
    category_id: int,
    limit_amount: str = "5000.00",
) -> dict[str, Any]:
    return response_object(
        await api.post(
            "/budgets/",
            json={
                "name": name,
                "period_type": "monthly",
                "billing_start_day": 1,
                "items": [{"category_id": category_id, "limit_amount": limit_amount}],
            },
        )
    )
