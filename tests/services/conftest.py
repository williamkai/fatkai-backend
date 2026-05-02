"""Service 層單元測試共用 fixtures（不依賴真實 DB / Redis）。"""

from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis

from app.features.auth.services.token_service import TokenService


@pytest.fixture
def mock_redis() -> AsyncMock:
    """Redis 非同步客戶端 mock（符合專案規範：使用 spec）。"""
    return AsyncMock(spec=Redis)


@pytest.fixture
def token_service() -> TokenService:
    """真實 TokenService（JWT 使用 settings.SECRET_KEY，僅記憶體運算）。"""
    return TokenService()
