# tests/services/test_fitness_pagination_tie_breaker.py
"""Exercise 分頁需要 id tie-breaker 才能形成 total order。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import Result
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.fitness.repositories import ExerciseRepository
from app.models import Exercise as _Exercise  # noqa: F401  # 觸發ORM mapper完整註冊


def _db_result() -> AsyncMock:
    result = MagicMock(spec=Result)
    result.scalars.return_value.unique.return_value.all.return_value = []
    result.mappings.return_value.all.return_value = []
    result.scalar.return_value = 0
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_exercises_given_default_sort_will_order_by_id_as_final_tie_breaker() -> None:
    db = _db_result()

    await ExerciseRepository(db).search_exercises(user_id=1, page=1, per_page=20)

    order_by = str(db.execute.await_args_list[-1].args[0]).split("ORDER BY", 1)[1]
    assert "exercises.id" in order_by
