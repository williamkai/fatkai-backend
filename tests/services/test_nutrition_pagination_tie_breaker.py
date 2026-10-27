# tests/services/test_nutrition_pagination_tie_breaker.py
"""FoodItem／DietLog 分頁需要 id tie-breaker 才能形成 total order。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.nutrition.repositories import DietLogRepository, FoodItemRepository
from app.models import FoodItem as _FoodItem  # noqa: F401  # 觸發ORM mapper完整註冊


def _db_result() -> AsyncMock:
    result = MagicMock(spec=Result)
    result.scalars.return_value.unique.return_value.all.return_value = []
    result.mappings.return_value.all.return_value = []
    result.scalar.return_value = 0
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


def _order_by_clause(compiled_sql: str) -> str:
    return compiled_sql.split("ORDER BY", 1)[1]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_foods_given_tied_sort_keys_will_order_by_id_as_final_tie_breaker() -> None:
    db = _db_result()

    await FoodItemRepository(db).search_foods(user_id=1, page=1, per_page=20)

    order_by = _order_by_clause(str(db.execute.await_args_list[-1].args[0]))
    assert "food_items.id" in order_by


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_logs_given_same_record_at_will_order_by_record_at_then_id() -> None:
    db = _db_result()

    await DietLogRepository(db).search_logs(user_id=1, page=1, per_page=20)

    order_by = _order_by_clause(str(db.execute.await_args_list[-1].args[0]))
    assert order_by.index("diet_logs.record_at") < order_by.index("diet_logs.id")
