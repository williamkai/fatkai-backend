"""SQLAlchemy Session 的單元測試替身設定。"""

from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSessionTransaction


def stub_begin_nested(mock_db: AsyncMock) -> None:
    """模擬 SAVEPOINT，供 begin_nested 的非同步 context manager 路徑使用。"""
    nested = AsyncMock(spec=AsyncSessionTransaction)
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=None)
    mock_db.begin_nested = MagicMock(return_value=nested)
