"""第二位一般 User 經 HTTP 嘗試讀寫他人的私人資源。"""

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


@pytest.mark.parametrize(
    ("endpoint", "module", "payload", "patch", "expected"),
    [
        (
            "/v1/workout-logs",
            ModuleCode.WORKOUT_LOG,
            {"title": "原標題", "start_time": "2026-10-01T00:00:00Z", "sets": []},
            {"title": "他人改寫"},
            404,
        ),
        (
            "/v1/notes",
            ModuleCode.NOTE,
            {"title": "原標題", "content": "原內容", "visibility": "private"},
            {"title": "他人改寫"},
            403,
        ),
        ("/v1/body-metrics", ModuleCode.BODY_METRIC, {"record_date": "2026-01-01", "weight": 70}, {"weight": 99}, 403),
    ],
)
async def test_private_resource_given_other_ordinary_user_will_deny_access_and_preserve_owner_data(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    endpoint: str,
    module: ModuleCode,
    payload: dict[str, Any],
    patch: dict[str, Any],
    expected: int,
) -> None:
    modules = frozenset({module})
    owner = auth_headers(await async_login(async_client, await api_user_factory.create(module_codes=modules)))
    created = await async_client.post(endpoint + "/", headers=owner, json=payload)
    assert created.status_code == 200, created.text
    original = created.json()["data"]
    url = f"{endpoint}/{original['id']}"
    other = auth_headers(await async_login(async_client, await api_user_factory.create(module_codes=modules)))

    if module is not ModuleCode.BODY_METRIC:
        denied = await async_client.get(url, headers=other)
        assert denied.status_code == expected
    responses = [
        await async_client.patch(url, headers=other, json=patch),
        await async_client.delete(url, headers=other),
    ]
    for denied in responses:
        assert denied.status_code == expected, denied.text
        assert denied.json()["result"] is False
    other_list = await async_client.get(endpoint + "/", headers=other)
    assert other_list.json()["data"]["items"] == []
    own_list = await async_client.get(endpoint + "/", headers=owner)
    [preserved] = own_list.json()["data"]["items"]
    assert preserved["id"] == original["id"]
    for field in patch:
        assert preserved[field] == original[field]
