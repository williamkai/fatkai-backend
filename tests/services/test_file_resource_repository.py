from collections.abc import Sequence
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.file.models import FileResource
from app.features.file.repositories import FileResourceRepository


def _db_with_rows(rows: Sequence[object]) -> AsyncMock:
    result = MagicMock()
    result.scalars.return_value.all.return_value = rows
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_by_user_and_urls_for_update_will_lock_in_id_order() -> None:
    rows = [SimpleNamespace(id=1), SimpleNamespace(id=2)]
    db = _db_with_rows(rows)

    result = await FileResourceRepository(db).get_by_user_and_urls_for_update(
        user_id=7,
        urls=["/v1/files/public/b.png", "/v1/files/public/a.png"],
    )

    statement = db.execute.await_args.args[0]
    assert result == rows
    assert "file_resources.user_id" in str(statement.whereclause)
    assert "file_resources.url" in str(statement.whereclause)
    assert str(statement._order_by_clauses[0]) == "file_resources.id"
    assert statement._for_update_arg is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_by_ids_for_update_will_lock_in_id_order() -> None:
    rows = [SimpleNamespace(id=1), SimpleNamespace(id=2)]
    db = _db_with_rows(rows)

    result = await FileResourceRepository(db).get_by_ids_for_update([2, 1])

    statement = db.execute.await_args.args[0]
    assert result == rows
    assert "file_resources.id" in str(statement.whereclause)
    assert str(statement._order_by_clauses[0]) == "file_resources.id"
    assert statement._for_update_arg is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_orphans_given_cutoff_will_select_only_strictly_older_records() -> None:
    db = _db_with_rows([])
    cutoff = datetime(2026, 7, 18, tzinfo=UTC)

    await FileResourceRepository(db).get_orphans(
        bound_exists=[FileResource.id == 999],
        created_before=cutoff,
        user_id=7,
    )

    statement = db.execute.await_args.args[0]
    where_sql = str(statement.whereclause)
    assert "file_resources.created_at <" in where_sql
    assert "file_resources.user_id" in where_sql
