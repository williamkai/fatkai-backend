# tests/services/test_finance_category_service.py
"""FinanceCategoryService 單元測試（Repository 以 mock）。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AccessDeniedError, ConflictError, DatabaseError, NotFoundError
from app.features.finance.repositories import FinanceCategoryRepository
from app.features.finance.schemas.category_schema import CategoryCreate, CategoryUpdate
from app.features.finance.services.finance_category_service import FinanceCategoryService
from tests.support.sqlalchemy_stubs import stub_begin_nested


def _category_row(
    *,
    id: int = 1,
    name: str = "外食",
    category_type: str = "expense",
    parent_id: int | None = None,
    is_system: bool = False,
    user_id: int | None = 1,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=id,
        client_uuid="11111111-1111-1111-1111-111111111111",
        name=name,
        category_type=category_type,
        parent_id=parent_id,
        is_system=is_system,
        user_id=user_id,
        icon=None,
        color=None,
        sort_order=0,
        parent=None,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


def _svc(mock_db: AsyncMock, category_repo: AsyncMock) -> FinanceCategoryService:
    stub_begin_nested(mock_db)
    category_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    return FinanceCategoryService(session=mock_db, category_repo=category_repo)


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_system_categories_given_repo_rows_will_map_to_category_read(mock_db: AsyncMock) -> None:
    """list_system_categories：不需要 user_id，直接把 repo 回傳的系統分類轉成 CategoryRead。"""
    rows = [
        _category_row(id=1, name="薪資收入", category_type="income", is_system=True, user_id=None),
        _category_row(id=2, name="餐飲", category_type="expense", is_system=True, user_id=None),
    ]
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.list_system_categories = AsyncMock(return_value=rows)
    svc = _svc(mock_db, category_repo)

    result = await svc.list_system_categories()

    category_repo.list_system_categories.assert_awaited_once_with()
    assert [c.id for c in result] == [1, 2]
    assert all(c.is_system for c in result)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_category_given_duplicate_name_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_category：同層同名已存在時拋 ConflictError。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.name_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(ConflictError, match="同層已存在"):
        await svc.create_category(
            1,
            CategoryCreate.model_validate({"name": "外食", "category_type": "expense"}),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_category_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_category：併發 INSERT UNIQUE 衝突時拋 ConflictError。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.name_exists = AsyncMock(return_value=False)
    category_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(ConflictError, match="同層已存在"):
        await svc.create_category(
            1,
            CategoryCreate.model_validate({"name": "外食", "category_type": "expense"}),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_child_category_given_parent_deleted_during_race_will_raise_not_found(
    mock_db: AsyncMock,
) -> None:
    """preflight讀到父分類存在後，並行刪除父分類造成FK違規時應回404，而非誤譯成重複命名409。"""
    parent = _category_row(id=1, name="餐飲", category_type="expense")
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=parent)
    category_repo.get_by_user_and_id = AsyncMock(return_value=None)
    category_repo.name_exists = AsyncMock(return_value=False)
    category_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(NotFoundError, match="找不到父層分類"):
        await svc.create_category(
            1,
            CategoryCreate.model_validate({"name": "早餐", "category_type": "expense", "parent_id": 1}),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_child_category_given_parent_deleted_before_lock_will_raise_not_found_without_insert(
    mock_db: AsyncMock,
) -> None:
    """parent 以 FOR UPDATE 鎖定讀取；並行 delete 先 commit 時鎖定查詢查無，回 404 且不 INSERT child。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=None)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(NotFoundError, match="找不到父層分類"):
        await svc.create_category(
            1,
            CategoryCreate.model_validate({"name": "早餐", "category_type": "expense", "parent_id": 1}),
        )

    category_repo.get_by_user_and_id_for_update.assert_awaited_once_with(1, 1)
    category_repo.get_by_user_and_id.assert_not_awaited()
    category_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_category_given_rename_duplicate_will_raise_conflict(mock_db: AsyncMock) -> None:
    """update_category：改名撞同層既有名稱時拋 ConflictError。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=_category_row(id=10, name="A"))
    category_repo.name_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(ConflictError, match="同層已存在"):
        await svc.update_category(1, 10, CategoryUpdate.model_validate({"name": "B"}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_category_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """update_category：併發改名 UNIQUE 衝突時拋 ConflictError。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=_category_row(id=10, name="A"))
    category_repo.get_by_user_and_id = AsyncMock(return_value=_category_row(id=10, name="A"))
    category_repo.name_exists = AsyncMock(return_value=False)
    category_repo.update = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(ConflictError, match="同層已存在"):
        await svc.update_category(1, 10, CategoryUpdate.model_validate({"name": "B"}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_category_given_refetch_returns_none_will_not_commit(mock_db: AsyncMock) -> None:
    """write成功後detail refetch若查無資料，必須在commit前失敗，避免durable寫入卻回錯誤。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.name_exists = AsyncMock(return_value=False)
    category_repo.create = AsyncMock(return_value=SimpleNamespace(id=10))
    category_repo.get_by_user_and_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(NotFoundError, match="找不到該分類"):
        await svc.create_category(
            1,
            CategoryCreate.model_validate({"name": "外食", "category_type": "expense"}),
        )

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_category_given_refetch_returns_none_will_not_commit(mock_db: AsyncMock) -> None:
    """write成功後detail refetch若查無資料，必須在commit前失敗，避免durable寫入卻回錯誤。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=_category_row(id=10, name="A"))
    category_repo.get_by_user_and_id = AsyncMock(return_value=None)
    category_repo.name_exists = AsyncMock(return_value=False)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(NotFoundError, match="找不到該分類"):
        await svc.update_category(1, 10, CategoryUpdate.model_validate({"name": "B"}))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_category_given_unused_custom_leaf_will_soft_delete_and_commit(mock_db: AsyncMock) -> None:
    category = _category_row(id=10)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=category)
    category_repo.has_delete_references = AsyncMock(return_value=False)
    category_repo.soft_delete = AsyncMock(return_value=True)
    svc = _svc(mock_db, category_repo)

    result = await svc.delete_category(user_id=1, category_id=10)

    assert result is True
    category_repo.soft_delete.assert_awaited_once_with(10)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_category_given_any_reference_will_conflict_before_delete(mock_db: AsyncMock) -> None:
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=_category_row(id=10))
    category_repo.has_delete_references = AsyncMock(return_value=True)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(ConflictError, match="仍被使用"):
        await svc.delete_category(user_id=1, category_id=10)

    category_repo.soft_delete.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_category_given_system_category_will_preserve_existing_access_denied(mock_db: AsyncMock) -> None:
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=_category_row(id=10, is_system=True))
    svc = _svc(mock_db, category_repo)

    with pytest.raises(AccessDeniedError, match="系統預設分類"):
        await svc.delete_category(user_id=1, category_id=10)

    category_repo.has_delete_references.assert_not_called()
    category_repo.soft_delete.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_category_given_existing_client_uuid_will_return_existing_without_write(
    mock_db: AsyncMock,
) -> None:
    """冪等重送：client_uuid 已存在 → 回既有分類，不檢查名稱、不 INSERT、不 commit。"""
    existing = _category_row(id=9)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    svc = _svc(mock_db, category_repo)
    category_repo.get_by_user_and_client_uuid = AsyncMock(return_value=existing)

    result = await svc.create_category(
        1,
        CategoryCreate.model_validate({"name": "外食", "category_type": "expense"}),
    )

    assert result.id == 9
    category_repo.name_exists.assert_not_awaited()
    category_repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_category_given_integrity_error_and_client_uuid_hit_will_return_existing(
    mock_db: AsyncMock,
) -> None:
    """INSERT 撞唯一約束後以 client_uuid 回查命中：代表自己的併發重送已成功 → 回既有資源而非 409。"""
    existing = _category_row(id=9)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.name_exists = AsyncMock(return_value=False)
    category_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, category_repo)
    category_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, existing])

    result = await svc.create_category(
        1,
        CategoryCreate.model_validate({"name": "外食", "category_type": "expense"}),
    )

    assert result.id == 9
    assert category_repo.get_by_user_and_client_uuid.await_count == 2
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_child_category_given_client_uuid_created_while_waiting_parent_lock_will_return_existing(
    mock_db: AsyncMock,
) -> None:
    """取得 parent row lock 後、name_exists 預檢前重查 client_uuid：等鎖期間已被同 key 請求建立
    → 回既有分類，不誤判成同層同名 409。"""
    parent = _category_row(id=1, name="餐飲", category_type="expense")
    winner = _category_row(id=9, name="早餐", parent_id=1)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_update = AsyncMock(return_value=parent)
    category_repo.name_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, category_repo)
    category_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, winner])

    result = await svc.create_category(
        1,
        CategoryCreate.model_validate({"name": "早餐", "category_type": "expense", "parent_id": 1}),
    )

    assert result.id == 9
    category_repo.name_exists.assert_not_awaited()
    category_repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
