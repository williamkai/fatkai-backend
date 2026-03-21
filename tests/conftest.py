# tests/conftest.py
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
def mock_db() -> AsyncMock:
    """共用的 AsyncSession mock，供需要顯式 session 的 Service 使用。"""
    return AsyncMock(spec=AsyncSession)
