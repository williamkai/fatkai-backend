from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.repositories import FinanceCategoryRepository


@pytest.fixture(autouse=True)
def stub_category_loaders(monkeypatch: pytest.MonkeyPatch) -> None:
    """此檔只驗SQL，不觸發跨feature ORM mapper組態。"""
    monkeypatch.setattr("app.features.finance.repositories.finance_category_repo.category_scalar_opts", lambda: [])


def _db_result(*, scalar: object = None, first: object = None) -> AsyncMock:
    result = MagicMock(spec=Result)
    result.scalar_one.return_value = scalar
    result.scalars.return_value.first.return_value = first
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_by_user_and_id_for_update_given_owner_will_owner_scope_and_lock_category() -> None:
    row = SimpleNamespace(id=11)
    db = _db_result(first=row)

    result = await FinanceCategoryRepository(db).get_by_user_and_id_for_update(user_id=7, category_id=11)

    statement = db.execute.await_args.args[0]
    where_sql = str(statement.whereclause)
    assert result is row
    assert "finance_categories.id" in where_sql
    assert "finance_categories.user_id" in where_sql
    assert statement._for_update_arg is not None
    assert statement.get_execution_options()["populate_existing"] is True


def _compiled_lock_clause(statement: Any) -> str:
    sql = str(statement.compile(dialect=postgresql.dialect()))
    return sql[sql.index(" FOR ") :]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reference_lookups_given_delete_path_will_use_key_share_while_delete_path_keeps_for_update() -> None:
    """交易／預算引用分類只加 FOR KEY SHARE（引用者互相相容，系統分類不成為跨使用者序列化點），
    delete／update／建子分類路徑仍是 FOR UPDATE，兩者互斥。"""
    reference_db = _db_result(first=SimpleNamespace(id=11))
    await FinanceCategoryRepository(reference_db).get_by_user_and_id_for_reference(user_id=7, category_id=11)
    batch_db = _db_result(first=None)
    batch_db.execute.return_value.scalars.return_value.unique.return_value.all.return_value = []
    await FinanceCategoryRepository(batch_db).get_by_ids_for_user_for_reference(7, [1, 2])
    update_db = _db_result(first=SimpleNamespace(id=11))
    await FinanceCategoryRepository(update_db).get_by_user_and_id_for_update(user_id=7, category_id=11)

    assert _compiled_lock_clause(reference_db.execute.await_args.args[0]).startswith(" FOR KEY SHARE")
    assert _compiled_lock_clause(batch_db.execute.await_args.args[0]).startswith(" FOR KEY SHARE")
    assert _compiled_lock_clause(update_db.execute.await_args.args[0]).startswith(" FOR UPDATE")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_has_delete_references_given_category_will_check_children_transactions_and_budget_items() -> None:
    db = _db_result(scalar=True)

    result = await FinanceCategoryRepository(db).has_delete_references(category_id=9)

    statement_sql = str(db.execute.await_args.args[0])
    assert result is True
    assert "finance_categories.parent_id" in statement_sql
    assert "finance_transactions.category_id" in statement_sql
    assert "finance_budget_items.category_id" in statement_sql
    # 交易的軟刪除必須被排除，否則刪光引用某分類的交易後，分類仍會被誤判成「still referenced」永遠刪不掉
    # （子分類那段已經有排除 deleted_at，這裡曾經漏掉、budget_items 沒有軟刪除機制故不需要）。
    assert "finance_transactions.deleted_at IS NULL" in statement_sql
