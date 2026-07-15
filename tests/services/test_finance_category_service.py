# tests/services/test_finance_category_service.py
"""FinanceCategoryService 單元測試（Repository 以 mock）。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError, DatabaseError
from app.features.finance.repositories import FinanceCategoryRepository
from app.features.finance.schemas.category_schema import CategoryCreate, CategoryUpdate
from app.features.finance.services.finance_category_service import FinanceCategoryService


def _category_row(
    *,
    id: int = 1,
    name: str = "外食",
    category_type: str = "expense",
    parent_id: int | None = None,
    is_system: bool = False,
    user_id: int = 1,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=id,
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
    return FinanceCategoryService(session=mock_db, category_repo=category_repo)


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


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
    """create_category：併發 INSERT UNIQUE 衝突時拋 ConflictError（M-13）。"""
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
async def test_update_category_given_rename_duplicate_will_raise_conflict(mock_db: AsyncMock) -> None:
    """update_category：改名撞同層既有名稱時拋 ConflictError。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id = AsyncMock(return_value=_category_row(id=10, name="A"))
    category_repo.name_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(ConflictError, match="同層已存在"):
        await svc.update_category(1, 10, CategoryUpdate.model_validate({"name": "B"}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_category_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """update_category：併發改名 UNIQUE 衝突時拋 ConflictError（M-13）。"""
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id = AsyncMock(return_value=_category_row(id=10, name="A"))
    category_repo.name_exists = AsyncMock(return_value=False)
    category_repo.update = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, category_repo)

    with pytest.raises(ConflictError, match="同層已存在"):
        await svc.update_category(1, 10, CategoryUpdate.model_validate({"name": "B"}))
