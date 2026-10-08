"""食物廠商／分類 Service：唯一性、不存在、使用中不可刪除與 commit 邊界。"""

from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import ConflictError, NotFoundError
from app.features.nutrition.repositories import FoodCategoryRepository, FoodVendorRepository
from app.features.nutrition.schemas.food_category_schema import FoodCategoryCreate, FoodCategoryUpdate
from app.features.nutrition.schemas.food_vendor_schema import FoodVendorCreate, FoodVendorUpdate
from app.features.nutrition.services import FoodCategoryService, FoodVendorService
from app.shared.constants import VendorChannel
from tests.utility.factory import build_food_category, build_food_vendor

pytestmark = pytest.mark.unit


def _vendor_service(mock_db: AsyncMock) -> tuple[FoodVendorService, AsyncMock]:
    repo = AsyncMock(spec=FoodVendorRepository)
    return FoodVendorService(mock_db, repo), repo


def _category_service(mock_db: AsyncMock) -> tuple[FoodCategoryService, AsyncMock]:
    repo = AsyncMock(spec=FoodCategoryRepository)
    return FoodCategoryService(mock_db, repo), repo


def _vendor_create() -> FoodVendorCreate:
    return FoodVendorCreate(code="family_mart", name="全家", channel=VendorChannel.CONVENIENCE_STORE)


async def test_create_vendor_given_new_code_and_name_will_commit_once(mock_db: AsyncMock) -> None:
    service, repo = _vendor_service(mock_db)
    repo.is_code_taken.return_value = False
    repo.is_name_taken.return_value = False
    created = build_food_vendor(code="family_mart", name="全家")
    created.id = 3
    repo.create.return_value = created

    result = await service.create_vendor(_vendor_create())

    assert (result.id, result.code, result.channel_label) == (3, "family_mart", "超商")
    mock_db.commit.assert_awaited_once()


@pytest.mark.parametrize(("code_taken", "name_taken"), [(True, False), (False, True)])
async def test_create_vendor_given_duplicate_code_or_name_will_raise_conflict_without_writing(
    mock_db: AsyncMock, code_taken: bool, name_taken: bool
) -> None:
    service, repo = _vendor_service(mock_db)
    repo.is_code_taken.return_value = code_taken
    repo.is_name_taken.return_value = name_taken

    with pytest.raises(ConflictError):
        await service.create_vendor(_vendor_create())

    repo.create.assert_not_called()
    mock_db.commit.assert_not_called()


async def test_update_vendor_given_missing_id_will_raise_not_found(mock_db: AsyncMock) -> None:
    service, repo = _vendor_service(mock_db)
    repo.get_by_id.return_value = None

    with pytest.raises(NotFoundError):
        await service.update_vendor(9, FoodVendorUpdate(name="新名"))

    mock_db.commit.assert_not_called()


async def test_update_vendor_given_name_taken_by_other_will_raise_conflict(mock_db: AsyncMock) -> None:
    service, repo = _vendor_service(mock_db)
    repo.get_by_id.return_value = build_food_vendor(code="a", name="舊名")
    repo.is_name_taken.return_value = True

    with pytest.raises(ConflictError):
        await service.update_vendor(1, FoodVendorUpdate(name="別人的名字"))

    repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_called()


async def test_update_vendor_given_no_effective_change_will_not_write_or_commit(mock_db: AsyncMock) -> None:
    service, repo = _vendor_service(mock_db)
    vendor = build_food_vendor(code="a", name="全家")
    vendor.id = 1
    repo.get_by_id.return_value = vendor

    result = await service.update_vendor(1, FoodVendorUpdate(name="全家"))

    assert result.name == "全家"
    repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_called()


async def test_delete_vendor_given_in_use_will_raise_conflict_and_keep_row(mock_db: AsyncMock) -> None:
    service, repo = _vendor_service(mock_db)
    repo.get_by_id.return_value = build_food_vendor(code="a", name="全家")
    repo.is_referenced.return_value = True

    with pytest.raises(ConflictError, match="改為停用"):
        await service.delete_vendor(1)

    repo.soft_delete.assert_not_called()
    mock_db.commit.assert_not_called()


async def test_delete_vendor_given_unused_will_soft_delete_and_commit(mock_db: AsyncMock) -> None:
    service, repo = _vendor_service(mock_db)
    repo.get_by_id.return_value = build_food_vendor(code="a", name="全家")
    repo.is_referenced.return_value = False

    assert await service.delete_vendor(1) is True

    repo.soft_delete.assert_awaited_once_with(1)
    mock_db.commit.assert_awaited_once()


@pytest.mark.parametrize("include_inactive", [True, False])
async def test_list_vendors_given_inactive_flag_will_forward_it_to_repository(
    mock_db: AsyncMock, include_inactive: bool
) -> None:
    service, repo = _vendor_service(mock_db)
    repo.list_all.return_value = []

    assert await service.list_vendors(include_inactive=include_inactive) == []

    repo.list_all.assert_awaited_once_with(include_inactive=include_inactive)


async def test_create_category_given_duplicate_name_will_raise_conflict(mock_db: AsyncMock) -> None:
    service, repo = _category_service(mock_db)
    repo.is_code_taken.return_value = False
    repo.is_name_taken.return_value = True

    with pytest.raises(ConflictError):
        await service.create_category(FoodCategoryCreate(code="rice_roll", name="飯糰壽司"))

    repo.create.assert_not_called()


async def test_update_category_given_missing_id_will_raise_not_found(mock_db: AsyncMock) -> None:
    service, repo = _category_service(mock_db)
    repo.get_by_id.return_value = None

    with pytest.raises(NotFoundError):
        await service.update_category(9, FoodCategoryUpdate(is_active=False))


async def test_delete_category_given_in_use_will_raise_conflict_and_keep_row(mock_db: AsyncMock) -> None:
    service, repo = _category_service(mock_db)
    repo.get_by_id.return_value = build_food_category(code="rice_roll", name="飯糰壽司")
    repo.is_referenced.return_value = True

    with pytest.raises(ConflictError):
        await service.delete_category(1)

    repo.soft_delete.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.parametrize("bad_code", ["Family", "1abc", "a", "with space", "中文"])
def test_vendor_create_given_invalid_code_will_reject(bad_code: str) -> None:
    with pytest.raises(ValueError, match="code"):
        FoodVendorCreate(code=bad_code, name="全家", channel=VendorChannel.OTHER)
