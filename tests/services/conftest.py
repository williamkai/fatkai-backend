"""Service 層單元測試共用 fixtures（不依賴真實 DB / Redis）。"""

from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.token_service import TokenService


@pytest.fixture
def mock_redis() -> AsyncMock:
    """Redis 非同步客戶端 mock（符合專案規範：使用 spec）。"""
    return AsyncMock(spec=Redis)


@pytest.fixture
def mock_async_session() -> AsyncMock:
    """AsyncSession mock（與根目錄 conftest 的 mock_db 相同用途，供 services 專用命名）。"""
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def token_service() -> TokenService:
    """真實 TokenService（JWT 使用 settings.SECRET_KEY，僅記憶體運算）。"""
    return TokenService()
