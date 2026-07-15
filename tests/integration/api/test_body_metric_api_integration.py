from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/body-metrics"
_RECORD_DATE = "2026-06-01"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_search_body_metrics_given_user_without_body_metric_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE + "/", headers=auth_headers(token))

    assert response.status_code == 403
    assert response.json() == {
        "result": False,
        "code": "AUTH_ACCESS_DENIED",
        "message": "您沒有 BODY_METRIC 模組的權限",
        "data": None,
    }


async def test_body_metric_lifecycle_given_user_with_body_metric_module_will_create_update_and_delete_log(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)

    await _assert_body_metric_list_is_empty(async_client, headers)
    created = await _create_body_metric(async_client, headers)
    log_id = created["id"]
    await _assert_body_metric_is_listed(async_client, headers, log_id, expected_weight=70.5)
    await _assert_latest_body_metric(async_client, headers, log_id, expected_weight=70.5)
    await _update_body_metric(async_client, headers, log_id)
    await _assert_latest_body_metric(async_client, headers, log_id, expected_weight=71.0)
    await _delete_body_metric(async_client, headers, log_id)
    await _assert_latest_body_metric_is_missing(async_client, headers)
    await _assert_body_metric_list_is_empty(async_client, headers)


async def _assert_body_metric_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert data == {"items": [], "total": 0, "page": 1, "per_page": 20, "total_pages": 0}


async def _create_body_metric(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    response = await client.post(
        _BASE + "/",
        headers=headers,
        json={
            "record_date": _RECORD_DATE,
            "weight": 70.5,
            "height": 175.0,
            "body_fat": 15.0,
        },
    )
    data = _success_data(response)
    assert isinstance(data["id"], int) and data["id"] > 0
    _assert_body_metric_contract(data, log_id=data["id"], expected_weight=70.5)
    return data


async def _assert_body_metric_is_listed(
    client: AsyncClient,
    headers: dict[str, str],
    log_id: int,
    *,
    expected_weight: float,
) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert {key: data[key] for key in ("total", "page", "per_page", "total_pages")} == {
        "total": 1,
        "page": 1,
        "per_page": 20,
        "total_pages": 1,
    }
    assert len(data["items"]) == 1
    _assert_body_metric_contract(data["items"][0], log_id=log_id, expected_weight=expected_weight)


async def _assert_latest_body_metric(
    client: AsyncClient,
    headers: dict[str, str],
    log_id: int,
    *,
    expected_weight: float,
) -> None:
    response = await client.get(_BASE + "/latest", headers=headers, params={"as_of_date": _RECORD_DATE})
    _assert_body_metric_contract(_success_data(response), log_id=log_id, expected_weight=expected_weight)


async def _update_body_metric(client: AsyncClient, headers: dict[str, str], log_id: int) -> None:
    response = await client.patch(f"{_BASE}/{log_id}", headers=headers, json={"weight": 71.0})
    _assert_body_metric_contract(_success_data(response), log_id=log_id, expected_weight=71.0)


async def _delete_body_metric(client: AsyncClient, headers: dict[str, str], log_id: int) -> None:
    response = await client.delete(f"{_BASE}/{log_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"result": True, "code": "SUCCESS", "message": "Success", "data": True}


async def _assert_latest_body_metric_is_missing(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.get(_BASE + "/latest", headers=headers, params={"as_of_date": _RECORD_DATE})
    assert response.status_code == 404
    assert response.json() == {
        "result": False,
        "code": "RES_NOT_FOUND",
        "message": "找不到任何身體數據紀錄",
        "data": None,
    }


def _assert_body_metric_contract(data: dict[str, Any], *, log_id: int, expected_weight: float) -> None:
    assert data == {
        "id": log_id,
        "record_date": _RECORD_DATE,
        "weight": expected_weight,
        "height": 175.0,
        "body_fat": 15.0,
        "activity_level": None,
        "bmr": None,
        "tdee": None,
        "goal_type": "maintain",
        "calorie_offset": 0,
        "target_calories": None,
    }


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert body["code"] == "SUCCESS"
    assert body["message"] == "Success"
    assert isinstance(body["data"], dict)
    return body["data"]
