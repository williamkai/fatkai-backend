from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient

from tests.integration.api.finance_test_support import (
    create_account,
    create_finance_api,
    resource_id,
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


async def test_create_account_given_duplicate_name_will_return_409(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    await create_account(api, name="重名帳戶")

    response = await api.post("/accounts/", json={"name": "重名帳戶", "account_type": "bank", "initial_balance": "0"})

    assert response.status_code == 409


async def test_update_account_given_duplicate_name_will_return_409(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    await create_account(api, name="既有名稱")
    other_id = resource_id(await create_account(api, name="待改名"))

    response = await api.patch(f"/accounts/{other_id}", json={"name": "既有名稱"})

    assert response.status_code == 409


async def test_create_account_given_same_client_uuid_replayed_will_return_existing_not_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    api = await create_finance_api(async_client, api_user_factory)
    payload = {"name": "冪等帳戶", "account_type": "bank", "initial_balance": "0", "client_uuid": str(uuid4())}
    first = response_object(await api.post("/accounts/", json=payload))

    replay = await api.post("/accounts/", json=payload)

    assert replay.status_code == 200
    assert resource_id(response_object(replay)) == resource_id(first)
