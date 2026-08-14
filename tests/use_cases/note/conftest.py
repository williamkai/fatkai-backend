"""note use_case 單元測試共用 fixtures（不依賴真實 DB / Redis）。"""

from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis


@pytest.fixture
def mock_redis() -> AsyncMock:
    """Redis 非同步客戶端 mock（符合專案規範：使用 spec）。"""
    return AsyncMock(spec=Redis)
