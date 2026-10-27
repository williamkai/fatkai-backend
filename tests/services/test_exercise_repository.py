"""ExerciseRepository鎖定查詢單元測試。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import Result
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.fitness.repositories import ExerciseRepository


@pytest.fixture(autouse=True)
def stub_scalar_loaders(monkeypatch: pytest.MonkeyPatch) -> None:
    """此檔只驗SQL，不觸發跨feature ORM mapper組態。"""
    monkeypatch.setattr("app.features.fitness.repositories.exercise_repo.exercise_scalar_opts", lambda: [])


def _db_with_row(row: object) -> AsyncMock:
    result = MagicMock(spec=Result)
    result.scalars.return_value.first.return_value = row
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_by_id_for_update_given_active_exercise_will_lock_it() -> None:
    row = SimpleNamespace(id=7)
    db = _db_with_row(row)

    result = await ExerciseRepository(db).get_by_id_for_update(7)

    statement = db.execute.await_args.args[0]
    where_clause = str(statement.whereclause)
    assert result is row
    assert "exercises.id" in where_clause
    assert "exercises.deleted_at IS NULL" in where_clause
    assert statement._for_update_arg is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_forked_item_for_update_given_owner_and_source_will_lock_pair() -> None:
    row = SimpleNamespace(id=9)
    db = _db_with_row(row)

    result = await ExerciseRepository(db).get_forked_item_for_update(3, 5)

    statement = db.execute.await_args.args[0]
    where_clause = str(statement.whereclause)
    assert result is row
    assert "exercises.creator_id" in where_clause
    assert "exercises.parent_id" in where_clause
    assert "exercises.deleted_at IS NULL" in where_clause
    assert statement._for_update_arg is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_by_name_and_part_given_name_and_part_will_match_active_public_root() -> None:
    row = SimpleNamespace(id=11)
    db = _db_with_row(row)

    result = await ExerciseRepository(db).get_public_by_name_and_part("臥推", "胸")

    statement = db.execute.await_args.args[0]
    where_clause = str(statement.whereclause)
    assert result is row
    assert "exercises.parent_id IS NULL" in where_clause
    assert "exercises.is_public" in where_clause
    assert "exercises.deleted_at IS NULL" in where_clause


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_by_name_and_part_given_no_match_will_return_none() -> None:
    db = _db_with_row(None)

    result = await ExerciseRepository(db).get_public_by_name_and_part("不存在", None)

    assert result is None
