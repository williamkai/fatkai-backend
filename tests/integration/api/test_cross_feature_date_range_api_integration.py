from typing import Any

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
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

_REVERSED_RANGE = {"start_date": "2026-07-19", "end_date": "2026-07-18"}


async def test_range_endpoints_given_reversed_dates_will_return_422_before_query(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC, ModuleCode.WORKOUT_LOG})
    )
    headers = auth_headers(await async_login(async_client, credentials))
    requests: tuple[tuple[str, str, dict[str, Any]], ...] = (
        ("GET", "/v1/diet-logs/", {"params": _REVERSED_RANGE}),
        ("GET", "/v1/diet-logs/summary", {"params": _REVERSED_RANGE}),
        ("GET", "/v1/body-metrics/", {"params": _REVERSED_RANGE}),
        ("GET", "/v1/workout-logs/", {"params": _REVERSED_RANGE}),
        ("GET", "/v1/workout-logs/filters/metadata", {"params": _REVERSED_RANGE}),
        ("POST", "/v1/workout-logs/dashboard", {"json": _REVERSED_RANGE}),
    )

    for method, path, kwargs in requests:
        response = await async_client.request(method, path, headers=headers, **kwargs)
        assert response.status_code == 422, (method, path, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert "end_date 不可早於 start_date" in response.json()["message"]
