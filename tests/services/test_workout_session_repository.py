"""WorkoutSessionRepository鎖定查詢單元測試。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import Result
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.fitness.repositories import WorkoutSessionRepository


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_session_with_details_for_update_given_owner_and_id_will_lock_owner_scoped_parent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(WorkoutSessionRepository, "_session_detail_opts", staticmethod(lambda: ()))
    row = SimpleNamespace(id=7, user_id=3)
    query_result = MagicMock(spec=Result)
    query_result.scalars.return_value.first.return_value = row
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=query_result)

    result = await WorkoutSessionRepository(db).get_session_with_details_for_update(7, 3)

    statement = db.execute.await_args.args[0]
    where_clause = str(statement.whereclause)
    assert result is row
    assert "workout_sessions.id" in where_clause
    assert "workout_sessions.user_id" in where_clause
    assert statement._for_update_arg is not None
    assert statement.get_execution_options()["populate_existing"] is True
