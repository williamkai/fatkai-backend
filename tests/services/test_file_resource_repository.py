from collections.abc import Sequence
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError
from app.features.file.models import FileResource
from app.features.file.repositories import AdminFileFilters, FileResourceRepository
from app.models import FileResource as _FileResource  # noqa: F401  # 觸發ORM mapper完整註冊


def _db_with_rows(rows: Sequence[object]) -> AsyncMock:
    result = MagicMock(spec=Result)
    result.scalars.return_value.all.return_value = rows
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


def _paginate_db() -> AsyncMock:
    """分頁查詢會同時取 items 與 total，回傳值結構與單純 scalars 的查詢不同。"""
    result = MagicMock(spec=Result)
    result.scalars.return_value.unique.return_value.all.return_value = []
    result.mappings.return_value.all.return_value = []
    result.scalar.return_value = 0
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_by_user_and_urls_for_update_given_urls_will_lock_in_id_order() -> None:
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
    assert "file_resources.purpose" in str(statement.whereclause)
    assert str(statement._order_by_clauses[0]) == "file_resources.id"
    assert statement._for_update_arg is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_by_ids_for_update_given_ids_will_lock_in_id_order() -> None:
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
async def test_paginate_admin_files_given_pagination_will_order_by_created_at_then_id() -> None:
    """Admin File清單分頁需要id tie-breaker才能形成total order。"""
    result = MagicMock(spec=Result)
    result.scalars.return_value.unique.return_value.all.return_value = []
    result.mappings.return_value.all.return_value = []
    result.scalar.return_value = 0
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)

    await FileResourceRepository(db).paginate_admin_files(page=1, per_page=20)

    order_by = str(db.execute.await_args_list[-1].args[0]).split("ORDER BY", 1)[1]
    assert order_by.index("file_resources.created_at") < order_by.index("file_resources.id")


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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_orphans_given_library_purpose_will_be_excluded() -> None:
    """素材庫資產本來就不綁任何內容，只看引用關係會被誤判成孤兒而遭批次清除。"""
    db = _db_with_rows([])

    await FileResourceRepository(db).get_orphans(
        bound_exists=[FileResource.id == 999],
        created_before=datetime(2026, 7, 18, tzinfo=UTC),
    )

    where_sql = str(db.execute.await_args.args[0].whereclause)
    assert "file_resources.purpose !=" in where_sql


@pytest.mark.unit
@pytest.mark.asyncio
async def test_paginate_admin_files_given_orphan_status_will_exclude_library_purpose() -> None:
    """列表的孤兒篩選必須和 get_orphans 用同一套定義，否則畫面與實際清除範圍會對不起來。"""
    db = _paginate_db()

    await FileResourceRepository(db).paginate_admin_files(
        page=1,
        per_page=20,
        filters=AdminFileFilters(bound_status="orphan", bound_exists=[FileResource.id == 999]),
    )

    where_sql = str(db.execute.await_args_list[-1].args[0]).split("WHERE", 1)[1]
    assert "file_resources.purpose !=" in where_sql


@pytest.mark.unit
@pytest.mark.asyncio
async def test_paginate_admin_files_given_library_status_will_filter_by_purpose() -> None:
    db = _paginate_db()

    await FileResourceRepository(db).paginate_admin_files(
        page=1, per_page=20, filters=AdminFileFilters(bound_status="library")
    )

    where_sql = str(db.execute.await_args_list[-1].args[0]).split("WHERE", 1)[1]
    assert "file_resources.purpose =" in where_sql


@pytest.mark.unit
@pytest.mark.asyncio
async def test_paginate_admin_files_given_unknown_bound_status_will_raise_business_error() -> None:
    """未知的 bound_status 不可靜默視為 all，否則拼錯的篩選會悄悄回傳全部檔案。"""
    db = _paginate_db()

    with pytest.raises(BusinessError, match="不支援的綁定狀態篩選"):
        await FileResourceRepository(db).paginate_admin_files(
            page=1, per_page=20, filters=AdminFileFilters(bound_status="bogus")
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_paginate_admin_files_given_keyword_and_media_type_will_filter_both() -> None:
    db = _paginate_db()

    await FileResourceRepository(db).paginate_admin_files(
        page=1,
        per_page=20,
        filters=AdminFileFilters(keyword="banner", media_type="video"),
    )

    where_sql = str(db.execute.await_args_list[-1].args[0]).split("WHERE", 1)[1]
    assert "lower(file_resources.filename) LIKE lower" in where_sql
    assert "file_resources.file_type LIKE" in where_sql
