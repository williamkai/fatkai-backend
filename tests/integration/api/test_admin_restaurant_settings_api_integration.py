"""後臺餐廳設定 API（issue #20 第 4 節）。"""

from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import settings
from tests.integration.api.restaurant_test_support import admin_headers, data_of

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_SETTINGS_PATH = f"{settings.API_V1_STR}/admin/restaurant/settings"
_DEFAULTS = {
    "cart_hold_minutes": 20,
    "payment_grace_minutes": 5,
    "max_active_carts_per_user": 3,
    "max_cart_quantity_per_user": 10,
}
_MINIMUMS = {
    "cart_hold_minutes": 5,
    "payment_grace_minutes": 1,
    "max_active_carts_per_user": 1,
    "max_cart_quantity_per_user": 1,
}
_MAXIMUMS = {
    "cart_hold_minutes": 60,
    "payment_grace_minutes": 15,
    "max_active_carts_per_user": 10,
    "max_cart_quantity_per_user": 99,
}
_INVALID_CASES = [
    pytest.param(field, value, id=f"{field}-{label}")
    for field in _DEFAULTS
    for label, value in (
        ("below-min", _MINIMUMS[field] - 1),
        ("above-max", _MAXIMUMS[field] + 1),
        ("fraction", 1.5),
        ("null", None),
    )
]


def _values(data: dict[str, Any]) -> dict[str, Any]:
    return {field: data[field] for field in _DEFAULTS}


async def test_get_restaurant_settings_given_fresh_database_will_return_defaults(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)

    data = data_of(await async_client.get(_SETTINGS_PATH, headers=headers))

    assert _values(data) == _DEFAULTS
    assert data["updated_at"]


async def test_update_restaurant_settings_given_partial_payload_will_change_only_given_fields(
    async_client: AsyncClient,
) -> None:
    headers = await admin_headers(async_client)
    before = data_of(await async_client.get(_SETTINGS_PATH, headers=headers))

    data = data_of(await async_client.patch(_SETTINGS_PATH, headers=headers, json={"cart_hold_minutes": 30}))

    assert _values(data) == _DEFAULTS | {"cart_hold_minutes": 30}
    assert data["updated_at"] > before["updated_at"]
    assert _values(data_of(await async_client.get(_SETTINGS_PATH, headers=headers))) == _values(data)


async def test_update_restaurant_settings_given_boundary_values_will_succeed(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)

    minimum = data_of(await async_client.patch(_SETTINGS_PATH, headers=headers, json=_MINIMUMS))
    maximum = data_of(await async_client.patch(_SETTINGS_PATH, headers=headers, json=_MAXIMUMS))

    assert _values(minimum) == _MINIMUMS
    assert _values(maximum) == _MAXIMUMS


@pytest.mark.parametrize(("field", "value"), _INVALID_CASES)
async def test_update_restaurant_settings_given_invalid_field_will_return_422(
    async_client: AsyncClient, field: str, value: float | None
) -> None:
    headers = await admin_headers(async_client)

    response = await async_client.patch(_SETTINGS_PATH, headers=headers, json={field: value})

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert _values(data_of(await async_client.get(_SETTINGS_PATH, headers=headers))) == _DEFAULTS


@pytest.mark.parametrize("payload", [pytest.param({}, id="empty"), pytest.param(_DEFAULTS, id="same-values")])
async def test_update_restaurant_settings_given_unchanged_values_will_not_touch_updated_at(
    async_client: AsyncClient, payload: dict[str, int]
) -> None:
    headers = await admin_headers(async_client)
    before = data_of(await async_client.get(_SETTINGS_PATH, headers=headers))

    data = data_of(await async_client.patch(_SETTINGS_PATH, headers=headers, json=payload))

    assert _values(data) == _DEFAULTS
    assert data["updated_at"] == before["updated_at"]
