# tests/services/test_nutrition_fork_utils.py
"""fork_food_item 共用函式單元測試（Repository 以 mock、ORM 以 SimpleNamespace 模擬）。

從 DietLogService._fork_food 抽出後（見 待辦 A），這裡是它唯一的直接單元測試來源；
DietLogService/FoodItemService 對它的呼叫都透過各自的既有 Repository mock 間接覆蓋。
"""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.utils import fork_food_item
from app.models import FoodItem
from tests.support.sqlalchemy_stubs import stub_begin_nested
from tests.utility.factory import build_food_item


def _food_item(**kwargs: object) -> FoodItem:
    """建立僅供屬性讀取的 FoodItem 實例（供 fork_food_item 與 inspect 使用）。"""
    f = build_food_item(name="測試飯")
    defaults: dict[str, object] = {
        "id": 1,
        "parent_id": None,
        "name": "測試飯",
        "brand": "品牌",
        "description": None,
        "serving_amount": 1.0,
        "serving_unit": "份",
        "total_servings": 1.0,
        "calories": 100.0,
        "protein": 10.0,
        "fat": 5.0,
        "saturated_fat": None,
        "trans_fat": None,
        "carbohydrates": 20.0,
        "sugar": None,
        "fiber": None,
        "sodium": 50.0,
        "is_public": True,
        "creator_id": 1,
        "last_editor_id": 1,
    }
    for k, v in {**defaults, **kwargs}.items():
        setattr(f, k, v)
    return f


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_item_given_original_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """原始食物不存在時拋 NotFoundError。"""
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=None)

    with pytest.raises(NotFoundError, match="找不到該食物"):
        await fork_food_item(mock_db, food_repo, 1, 1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_item_given_private_own_will_return_same_instance(mock_db: AsyncMock) -> None:
    """已是本人私有食物時直接回傳，不另建 Fork。"""
    mine = _food_item(id=5, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=mine)

    got = await fork_food_item(mock_db, food_repo, 5, 1)

    assert got.id == 5
    food_repo.get_forked_item.assert_not_awaited()
    food_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_item_given_private_other_user_will_raise_not_found(mock_db: AsyncMock) -> None:
    """他人私人食物時與不存在同拋 NotFoundError（IDOR 防護，不洩漏 id 存在性）。"""
    others_private = _food_item(id=5, is_public=False, creator_id=99)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=others_private)

    with pytest.raises(NotFoundError, match="找不到該食物項目"):
        await fork_food_item(mock_db, food_repo, 5, 1)

    food_repo.get_forked_item.assert_not_awaited()
    food_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_item_given_existing_fork_will_return_fork(mock_db: AsyncMock) -> None:
    """已 Fork 過則回傳既有私有複本，不重複建立。"""
    public_src = _food_item(id=10, is_public=True, creator_id=999)
    forked = _food_item(id=20, parent_id=10, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=forked)

    got = await fork_food_item(mock_db, food_repo, 10, 1)

    assert got.id == 20
    food_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_item_given_public_no_fork_yet_will_clone_and_create(mock_db: AsyncMock) -> None:
    """公開庫食物首次引用時複製為私有並 create，client_uuid 未指定時隨機產生。"""
    stub_begin_nested(mock_db)
    public_src = _food_item(id=10, is_public=True, creator_id=999)
    new_fork = _food_item(id=30, parent_id=10, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(return_value=new_fork)

    got = await fork_food_item(mock_db, food_repo, 10, 1)

    assert got.id == 30
    food_repo.create.assert_awaited_once()
    call_data = food_repo.create.await_args[0][0]
    assert call_data["parent_id"] == 10
    assert call_data["is_public"] is False
    assert call_data["creator_id"] == 1
    assert call_data["client_uuid"] is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_item_given_client_uuid_will_use_it_on_new_fork(mock_db: AsyncMock) -> None:
    """呼叫端指定 client_uuid 時（例如 FoodItemService.create_food），新建 fork 要用這個值，不隨機產生。"""
    stub_begin_nested(mock_db)
    requested_uuid = uuid4()
    public_src = _food_item(id=10, is_public=True, creator_id=999)
    new_fork = _food_item(id=30, parent_id=10, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(return_value=new_fork)

    await fork_food_item(mock_db, food_repo, 10, 1, client_uuid=requested_uuid)

    call_data = food_repo.create.await_args[0][0]
    assert call_data["client_uuid"] == requested_uuid


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_item_given_integrity_error_will_return_existing_fork(mock_db: AsyncMock) -> None:
    """併發 UNIQUE 衝突時冪等回傳既有 fork。"""
    stub_begin_nested(mock_db)
    public_src = _food_item(id=10, is_public=True, creator_id=999)
    forked = _food_item(id=20, parent_id=10, is_public=False, creator_id=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    food_repo.get_forked_item_for_update = AsyncMock(side_effect=[None, forked])
    food_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)

    got = await fork_food_item(mock_db, food_repo, 10, 1)

    assert got.id == 20
    assert food_repo.get_forked_item_for_update.await_count == 2


class _ClientUuidUniqueViolationError(Exception):
    """模擬 asyncpg 回報的 client_uuid 唯一索引違反，附上可辨識的 constraint_name。"""

    constraint_name = "ix_food_items_client_uuid"


def _raise_db_client_uuid_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, _ClientUuidUniqueViolationError("dup"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_food_item_given_client_uuid_owned_by_other_user_will_raise_conflict(mock_db: AsyncMock) -> None:
    """INSERT 撞 client_uuid 唯一索引且查無自己的 Fork（該值屬於他人）→ 409 ConflictError 而非 500 DatabaseError。"""
    stub_begin_nested(mock_db)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=_food_item(id=10, is_public=True, creator_id=999))
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(side_effect=_raise_db_client_uuid_violation)

    with pytest.raises(ConflictError, match="用戶端識別碼衝突"):
        await fork_food_item(mock_db, food_repo, 10, 1, client_uuid=uuid4())
