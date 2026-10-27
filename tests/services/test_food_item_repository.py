"""FoodItemRepository 查詢語句單元測試（此檔只驗 SQL，不觸資料庫）。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.nutrition.repositories import FoodItemRepository
from app.models import FoodItem as _FoodItem  # noqa: F401  # 觸發ORM mapper完整註冊


def _db_with_row(row: object) -> AsyncMock:
    result = MagicMock(spec=Result)
    result.scalars.return_value.first.return_value = row
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_by_name_and_brand_given_active_public_root_will_match() -> None:
    row = SimpleNamespace(id=7)
    db = _db_with_row(row)

    result = await FoodItemRepository(db).get_public_by_name_and_brand("燕麥", "桂格")

    statement = db.execute.await_args.args[0]
    where_clause = str(statement.whereclause)
    assert result is row
    assert "food_items.parent_id IS NULL" in where_clause
    assert "food_items.is_public" in where_clause
    assert "food_items.deleted_at IS NULL" in where_clause


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_by_name_and_brand_given_no_match_will_return_none() -> None:
    db = _db_with_row(None)

    result = await FoodItemRepository(db).get_public_by_name_and_brand("不存在", None)

    assert result is None
