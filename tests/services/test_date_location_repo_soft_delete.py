# tests/services/test_date_location_repo_soft_delete.py
"""DateLocationRepository 圖片引用查詢：已軟刪除的地點不得再視為綁定檔案。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import Column, Integer
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.date_invite.repositories import DateLocationRepository


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_referenced_file_ids_given_query_will_exclude_soft_deleted_locations() -> None:
    db = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalars.return_value.all.return_value = [5]
    db.execute = AsyncMock(return_value=result)

    ids = await DateLocationRepository(db).list_referenced_file_ids([5, 6])

    sql = str(db.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert "deleted_at IS NULL" in sql
    assert ids == {5}


@pytest.mark.unit
def test_file_bound_exists_given_condition_will_exclude_soft_deleted_locations() -> None:
    condition = DateLocationRepository.file_bound_exists(Column("id", Integer))

    sql = str(condition.compile(dialect=postgresql.dialect()))
    assert "deleted_at IS NULL" in sql
