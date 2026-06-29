# tests/integration/conftest.py
from __future__ import annotations

import asyncio
from collections.abc import Generator

import pytest

from app.core.config import settings


async def _flush_test_redis() -> None:
    """清空測試 Redis DB，避免 permission_epoch / token_blacklist 跨測試殘留。"""
    from app.database.redis import redis_manager

    await redis_manager.close()
    redis_manager.init()
    async with redis_manager.get_client() as client:
        await client.flushdb()
    await redis_manager.close()


@pytest.fixture(autouse=True)
def flush_redis_for_integration() -> Generator[None]:
    """每個 integration 測試前後 FLUSHDB（需使用測試專用 Redis DB index）。"""
    if settings.MODE != "testing":
        pytest.skip("integration test 僅在 testing MODE 下執行，避免誤刪非測試資料庫。")
    asyncio.run(_flush_test_redis())
    yield
    asyncio.run(_flush_test_redis())


@pytest.fixture(autouse=True)
def isolate_db_schema() -> None:
    """
    僅在 MODE=testing 時啟用 integration 測試。

    資料庫建表/清表（create_all/drop_all）會放在測試函式內，
    避免 async fixture 與 function loop 之間造成 asyncpg 的不同 loop 綁定問題。
    """

    if settings.MODE != "testing":
        pytest.skip("integration test 僅在 testing MODE 下執行，避免誤刪非測試資料庫。")
