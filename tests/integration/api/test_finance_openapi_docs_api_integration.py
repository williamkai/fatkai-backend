"""Finance OpenAPI 說明契約：固定交易共通規則、PATCH null 規則與 partition 重送行為（R-031、R-037、R-042）。"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_finance_openapi_given_transaction_and_partition_docs_will_state_public_rules(
    async_client: AsyncClient,
) -> None:
    paths = (await async_client.get("/openapi.json")).json()["paths"]

    create_desc = paths["/v1/finance/transactions/"]["post"]["description"]
    update_desc = paths["/v1/finance/transactions/{tx_id}"]["patch"]["description"]
    partition_desc = paths["/v1/finance/accounts/{account_id}/partition"]["post"]["description"]

    assert "所有類型的 `amount` 都必須大於 0" in create_desc
    assert "一律存為 `null`" in create_desc
    assert "不可設為 `null`" in update_desc
    assert "送 `null` 代表清除" in update_desc
    assert "同名回 400" in partition_desc
