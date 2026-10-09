# tests/services/test_food_item_service.py
"""FoodItemService 單元測試（Repository 以 mock、ORM 以 SimpleNamespace 模擬）。"""

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AccessDeniedError, ConflictError, DatabaseError, NotFoundError
from app.features.nutrition.repositories import FoodCategoryRepository, FoodItemRepository, FoodVendorRepository
from app.features.nutrition.schemas.food_item_schema import (
    AdminFoodSearchParams,
    FoodCreate,
    FoodSearchParams,
    FoodUpdate,
)
from app.features.nutrition.services import FoodItemService
from app.models import FoodItem
from app.shared.constants import RoleName, SearchScope
from app.shared.security import TokenUser
from app.shared.types import PaginationResult


def _food_row(
    *,
    id: int = 1,
    name: str = "燕麥",
    brand: str | None = "桂格",
    description: str | None = None,
    serving_amount: float = 100.0,
    serving_unit: str = "g",
    total_servings: float = 1.0,
    calories: float = 300.0,
    protein: float = 10.0,
    fat: float = 5.0,
    carbohydrates: float = 50.0,
    saturated_fat: float | None = None,
    trans_fat: float | None = None,
    sugar: float | None = None,
    fiber: float | None = None,
    sodium: float | None = None,
    is_public: bool = True,
    creator_id: int | None = 1,
    parent_id: int | None = None,
    client_uuid: object = None,
    updated_at: datetime | None = None,
) -> FoodItem:
    """建立可供 FoodRead.model_validate 使用的假食物物件。"""
    return FoodItem(
        id=id,
        name=name,
        brand=brand,
        description=description,
        serving_amount=serving_amount,
        serving_unit=serving_unit,
        total_servings=total_servings,
        calories=calories,
        protein=protein,
        fat=fat,
        carbohydrates=carbohydrates,
        saturated_fat=saturated_fat,
        trans_fat=trans_fat,
        sugar=sugar,
        fiber=fiber,
        sodium=sodium,
        is_public=is_public,
        creator_id=creator_id,
        parent_id=parent_id,
        client_uuid=client_uuid or uuid4(),
        updated_at=updated_at or datetime(2026, 1, 1, tzinfo=UTC),
    )


def _token(user_id: int, *, admin: bool = False) -> TokenUser:
    role = RoleName.ADMIN if admin else RoleName.USER
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=role, active_modules=[])


def _minimal_create() -> FoodCreate:
    """建立合法之 FoodCreate（營養欄位最小填寫）。"""
    return FoodCreate(
        name="蛋",
        brand="品牌",
        description=None,
        serving_amount=Decimal("1"),
        serving_unit="份",
        total_servings=Decimal("1"),
        calories=Decimal("1"),
        protein=Decimal("1"),
        fat=Decimal("1"),
        carbohydrates=Decimal("1"),
        sodium=None,
        sugar=None,
        fiber=None,
        saturated_fat=None,
        trans_fat=None,
        vendor_ids=None,
        category_id=None,
        caffeine=None,
        allergens=None,
    )


def _stub_begin_nested(mock_db: AsyncMock) -> None:
    """模擬 SAVEPOINT，供 create_food 的 begin_nested 路徑使用。"""
    nested = AsyncMock()
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=None)
    mock_db.begin_nested = MagicMock(return_value=nested)


def _svc(mock_db: AsyncMock, food_repo: AsyncMock) -> FoodItemService:
    return FoodItemService(
        mock_db,
        food_repo,
        AsyncMock(spec=FoodVendorRepository),
        AsyncMock(spec=FoodCategoryRepository),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_food_by_id_given_not_found_will_raise_not_found(mock_db: AsyncMock) -> None:
    """get_food_by_id：Repository 無資料時拋 NotFoundError。"""
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(NotFoundError, match="找不到該食物"):
        await svc.get_food_by_id(99, _token(1))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_food_by_id_given_private_other_user_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """get_food_by_id：私人食物且非建立者、非 admin 時拋 AccessDeniedError。"""
    food = _food_row(id=1, is_public=False, creator_id=2)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(AccessDeniedError, match="無權查看"):
        await svc.get_food_by_id(1, _token(99))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_food_by_id_given_private_creator_will_return_read(mock_db: AsyncMock) -> None:
    """get_food_by_id：建立者可讀自己的私人食物。"""
    food = _food_row(id=3, is_public=False, creator_id=5, name="私藏")
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_repo)

    result = await svc.get_food_by_id(3, _token(5))
    assert result.id == 3
    assert result.name == "私藏"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_food_by_id_given_private_other_user_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """普通 Food API 不因 Admin 身分放寬私人食物 owner scope。"""
    food = _food_row(id=4, is_public=False, creator_id=2)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(AccessDeniedError, match="無權查看"):
        await svc.get_food_by_id(4, _token(9, admin=True))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_food_by_id_given_public_will_return_read(mock_db: AsyncMock) -> None:
    """get_food_by_id：公開食物任何登入使用者皆可讀。"""
    food = _food_row(id=6, is_public=True, creator_id=99)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_repo)

    result = await svc.get_food_by_id(6, _token(1))
    assert result.name == "燕麥"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_foods_given_repo_page_will_map_to_page_data(mock_db: AsyncMock) -> None:
    """search_foods：將 Repository 分頁結果轉成 PageData[FoodRead]。"""
    row = _food_row(id=10, name="豆腐")
    page = PaginationResult(
        items=[row],
        total=1,
        page=1,
        per_page=20,
        total_pages=1,
    )
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.search_foods = AsyncMock(return_value=page)
    svc = _svc(mock_db, food_repo)

    params = FoodSearchParams.model_validate(
        {
            "keyword": "豆",
            "scope": SearchScope.ALL.value,
            "page": 1,
            "per_page": 20,
            "sort_by": "calories",
            "order": "asc",
        }
    )
    result = await svc.search_foods(7, params)

    food_repo.search_foods.assert_awaited_once_with(
        user_id=7,
        keyword="豆",
        scope=SearchScope.ALL,
        page=1,
        per_page=20,
        sort_by="calories",
        order="asc",
        mine_first=True,
        vendor_id=None,
        channel=None,
        category_id=None,
    )
    assert result.total == 1
    assert result.items[0].id == 10
    assert result.items[0].name == "豆腐"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_food_items_for_admin_given_filters_will_map_page_data(mock_db: AsyncMock) -> None:
    """Admin 查詢：傳遞全域篩選並將 Repository 分頁結果轉成 FoodRead。"""
    row = _food_row(id=11, name="私人豆腐", is_public=False, creator_id=9)
    page = PaginationResult(items=[row], total=1, page=2, per_page=10, total_pages=1)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.search_food_items_for_admin = AsyncMock(return_value=page)
    svc = _svc(mock_db, food_repo)
    params = AdminFoodSearchParams(
        keyword="豆腐",
        is_public=False,
        creator_id=9,
        page=2,
        per_page=10,
        sort_by="name",
        order="asc",
    )

    result = await svc.search_food_items_for_admin(params)

    food_repo.search_food_items_for_admin.assert_awaited_once_with(
        keyword="豆腐",
        is_public=False,
        creator_id=9,
        page=2,
        per_page=10,
        sort_by="name",
        order="asc",
    )
    assert result.total == 1
    assert result.items[0].id == 11


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_existing_client_uuid_will_short_circuit_without_create(mock_db: AsyncMock) -> None:
    """create_food：重送相同 client_uuid 時直接回傳既有資源，不查名稱、不呼叫 create。"""
    existing = _food_row(id=42, name="蛋", brand="品牌")
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_user_and_client_uuid = AsyncMock(return_value=existing)
    svc = _svc(mock_db, food_repo)

    result = await svc.create_food(1, _minimal_create())

    assert result.id == 42
    food_repo.get_public_by_name_and_brand.assert_not_awaited()
    food_repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_existing_public_root_not_forked_yet_will_fork_it(mock_db: AsyncMock) -> None:
    """create_food：同名同品牌的公開項目已存在、我還沒 fork 過時，建立 fork（不是回傳公開根項目本身），
    並用我送出的營養素覆寫這筆私人 fork——分支的意義是讓我的版本可以跟公開版分道揚鑣，不繼承對方的舊數值。"""
    _stub_begin_nested(mock_db)
    mock_db.commit = AsyncMock()
    existing_public = _food_row(id=10, name="蛋", brand="品牌", is_public=True, calories=999.0)
    new_fork = _food_row(id=50, name="蛋", brand="品牌", is_public=False, creator_id=3, parent_id=10, calories=999.0)
    overwritten_fork = _food_row(id=50, name="蛋", brand="品牌", is_public=False, creator_id=3, parent_id=10)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    food_repo.get_public_by_name_and_brand = AsyncMock(return_value=existing_public)
    food_repo.get_by_id_for_update = AsyncMock(return_value=existing_public)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(return_value=new_fork)
    food_repo.update_instance = AsyncMock(return_value=overwritten_fork)
    food_repo.get_read_by_id_fresh = AsyncMock(return_value=overwritten_fork)
    svc = _svc(mock_db, food_repo)

    body = _minimal_create().model_copy(update={"name": "蛋", "brand": "品牌"})
    result = await svc.create_food(3, body)

    assert result.id == 50
    food_repo.create.assert_awaited_once()
    payload = food_repo.create.await_args[0][0]
    assert payload["is_public"] is False
    assert payload["parent_id"] == 10
    assert payload["client_uuid"] == body.client_uuid

    food_repo.update_instance.assert_awaited_once()
    fork_arg, own_data = food_repo.update_instance.await_args[0]
    assert fork_arg is new_fork
    assert "name" not in own_data
    assert "brand" not in own_data
    assert "client_uuid" not in own_data
    assert own_data["calories"] == body.calories
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_existing_public_root_already_forked_will_return_existing_fork(
    mock_db: AsyncMock,
) -> None:
    """create_food：同名同品牌的公開項目已存在、我已經 fork 過時，不重複建立，但仍會用這次送出的營養素
    覆寫既有 fork（fork 內容永遠反映使用者最後一次送出的資料，不是凍結在第一次 fork 當下）。"""
    _stub_begin_nested(mock_db)
    mock_db.commit = AsyncMock()
    existing_public = _food_row(id=10, name="蛋", brand="品牌", is_public=True)
    existing_fork = _food_row(id=55, name="蛋", brand="品牌", is_public=False, creator_id=3, parent_id=10)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    food_repo.get_public_by_name_and_brand = AsyncMock(return_value=existing_public)
    food_repo.get_by_id_for_update = AsyncMock(return_value=existing_public)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=existing_fork)
    food_repo.update_instance = AsyncMock(return_value=existing_fork)
    food_repo.get_read_by_id_fresh = AsyncMock(return_value=existing_fork)
    svc = _svc(mock_db, food_repo)

    body = _minimal_create().model_copy(update={"name": "蛋", "brand": "品牌"})
    result = await svc.create_food(3, body)

    assert result.id == 55
    food_repo.create.assert_not_awaited()
    food_repo.update_instance.assert_awaited_once()
    assert food_repo.update_instance.await_args[0][0] is existing_fork
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_no_existing_public_will_create_root_then_fork(mock_db: AsyncMock) -> None:
    """create_food：全新食物時建立公開根項目後立刻幫自己 fork，回傳 fork 而非根項目。
    根項目自己的 client_uuid 用新產生的值，obj_in.client_uuid 留給 fork。"""
    _stub_begin_nested(mock_db)
    mock_db.commit = AsyncMock()
    new_root = _food_row(id=20, name="優格", brand="B", is_public=True, creator_id=3, parent_id=None)
    new_fork = _food_row(id=21, name="優格", brand="B", is_public=False, creator_id=3, parent_id=20)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    food_repo.get_public_by_name_and_brand = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(side_effect=[new_root, new_fork])
    food_repo.get_by_id_for_update = AsyncMock(return_value=new_root)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.get_read_by_id_fresh = AsyncMock(return_value=new_fork)
    svc = _svc(mock_db, food_repo)

    body = _minimal_create().model_copy(update={"name": "優格", "brand": "B"})
    result = await svc.create_food(3, body)

    assert food_repo.create.await_count == 2
    root_payload = food_repo.create.await_args_list[0][0][0]
    assert root_payload["creator_id"] == 3
    assert root_payload["last_editor_id"] == 3
    assert root_payload["is_public"] is True
    assert root_payload["parent_id"] is None
    assert root_payload["name"] == "優格"
    assert root_payload["client_uuid"] != body.client_uuid

    fork_payload = food_repo.create.await_args_list[1][0][0]
    assert fork_payload["is_public"] is False
    assert fork_payload["parent_id"] == 20
    assert fork_payload["client_uuid"] == body.client_uuid

    mock_db.commit.assert_awaited_once()
    assert result.id == 21


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_client_uuid_race_after_integrity_error_will_return_existing_fork(
    mock_db: AsyncMock,
) -> None:
    """create_food：根項目 INSERT 因併發撞到唯一約束，但這時另一個相同 client_uuid 的重送已經完成（fork 已建立）
    時，直接回查回傳那個 fork，不再嘗試用名稱／品牌找公開項目。"""
    _stub_begin_nested(mock_db)
    client_uuid = uuid4()
    existing_fork = _food_row(id=99, name="蛋", brand="品牌", is_public=False, parent_id=10)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, existing_fork])
    food_repo.get_public_by_name_and_brand = AsyncMock(return_value=None)
    food_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, food_repo)

    body = _minimal_create().model_copy(update={"client_uuid": client_uuid})
    result = await svc.create_food(1, body)

    assert result.id == 99
    assert food_repo.get_by_user_and_client_uuid.await_count == 2
    food_repo.get_public_by_name_and_brand.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_integrity_error_and_race_public_found_will_fork_it(mock_db: AsyncMock) -> None:
    """create_food：根項目 INSERT 撞到名稱／品牌唯一約束（另一個併發請求搶先建立同名公開項目）時，
    改用剛出現的公開項目來 fork，不拋 409。"""
    _stub_begin_nested(mock_db)
    mock_db.commit = AsyncMock()
    raced_public = _food_row(id=30, name="吐司", brand=None, is_public=True)
    new_fork = _food_row(id=31, name="吐司", brand=None, is_public=False, creator_id=1, parent_id=30)
    create_calls = {"count": 0}

    def _create_side_effect(*_args: object, **_kwargs: object) -> FoodItem:
        create_calls["count"] += 1
        if create_calls["count"] == 1:
            _raise_db_unique_violation()
        return new_fork

    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, None, None])
    food_repo.get_public_by_name_and_brand = AsyncMock(side_effect=[None, raced_public])
    food_repo.create = AsyncMock(side_effect=_create_side_effect)
    food_repo.get_by_id_for_update = AsyncMock(return_value=raced_public)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    food_repo.update_instance = AsyncMock(return_value=new_fork)
    food_repo.get_read_by_id_fresh = AsyncMock(return_value=new_fork)
    svc = _svc(mock_db, food_repo)

    body = _minimal_create().model_copy(update={"name": "吐司", "brand": None})
    result = await svc.create_food(1, body)

    assert result.id == 31
    assert food_repo.get_public_by_name_and_brand.await_count == 2
    food_repo.update_instance.assert_awaited_once()
    assert food_repo.update_instance.await_args[0][0] is new_fork
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_integrity_error_and_no_race_public_found_will_raise_conflict(
    mock_db: AsyncMock,
) -> None:
    """create_food：INSERT 撞到唯一約束，但事後查不到 client_uuid 也查不到同名公開項目（理論上不該發生的
    邊界狀況）時，才 fallback 拋 ConflictError。"""
    _stub_begin_nested(mock_db)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, None])
    food_repo.get_public_by_name_and_brand = AsyncMock(side_effect=[None, None])
    food_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(ConflictError, match="重複建立"):
        await svc.create_food(1, _minimal_create())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_food_given_no_effective_change_will_skip_commit(mock_db: AsyncMock) -> None:
    """update_food：欄位與現值相同時不呼叫 update_instance、不 commit。"""
    mock_db.commit = AsyncMock()
    food = _food_row(id=1, name="蛋", brand="品牌")
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id_for_update = AsyncMock(return_value=food)
    food_repo.update_instance = AsyncMock()
    svc = _svc(mock_db, food_repo)

    obj_in = FoodUpdate.model_validate({"name": "蛋"})
    await svc.update_food(1, _token(1), obj_in)

    food_repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_food_given_change_will_update_last_editor_and_commit(mock_db: AsyncMock) -> None:
    """update_food：有實際變更時以 update_instance 更新並帶入 last_editor_id、commit。"""
    mock_db.commit = AsyncMock()
    food = _food_row(id=2, name="舊名", brand="X")
    updated = _food_row(id=2, name="新名", brand="X")
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id_for_update = AsyncMock(return_value=food)
    food_repo.is_food_exists = AsyncMock(return_value=False)
    food_repo.update_instance = AsyncMock(return_value=updated)
    food_repo.get_read_by_id_fresh = AsyncMock(return_value=updated)
    svc = _svc(mock_db, food_repo)

    obj_in = FoodUpdate.model_validate({"name": "新名"})
    result = await svc.update_food(2, _token(8), obj_in)

    food_repo.update_instance.assert_awaited_once_with(
        food,
        {"name": "新名", "last_editor_id": 8},
    )
    mock_db.commit.assert_awaited_once()
    assert result.name == "新名"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_food_given_duplicate_root_key_will_raise_conflict(mock_db: AsyncMock) -> None:
    """Wiki編輯仍以原creator scope檢查root name／brand衝突。"""
    food = _food_row(id=2, name="舊名", brand="X", creator_id=3)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id_for_update = AsyncMock(return_value=food)
    food_repo.is_food_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(ConflictError, match="重複建立"):
        await svc.update_food(2, _token(8), FoodUpdate.model_validate({"name": "重複名"}))

    food_repo.is_food_exists.assert_awaited_once_with("重複名", "X", exclude_id=2)
    food_repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_food_given_concurrently_hard_deleted_will_raise_not_found(mock_db: AsyncMock) -> None:
    """M-SP2-B01-05：並行 hard DELETE 勝出時，locked active-only 查詢應直接找不到 row 並回 404，
    不可繼續對 stale ORM instance 做 update_instance（避免 StaleDataError 被翻成未翻譯 500）。"""
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id_for_update = AsyncMock(return_value=None)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(NotFoundError, match="找不到該食物項目"):
        await svc.update_food(2, _token(8), FoodUpdate.model_validate({"name": "不應寫入"}))

    food_repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_food_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """Fast check後的競態UNIQUE衝突仍穩定轉成409。"""
    food = _food_row(id=2, name="舊名", brand="X", creator_id=3)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_read_by_id_for_update = AsyncMock(return_value=food)
    food_repo.is_food_exists = AsyncMock(return_value=False)
    food_repo.update_instance = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(ConflictError, match="重複建立"):
        await svc.update_food(2, _token(8), FoodUpdate.model_validate({"name": "競態名"}))

    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_food_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_food：食物不存在時拋 NotFoundError。"""
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=None)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(NotFoundError, match="找不到該食物"):
        await svc.delete_food(9, _token(1))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_food_given_not_creator_nor_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """delete_food：非建立者且非 admin 不可刪除。"""
    food = _food_row(id=7, creator_id=2)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_food(7, _token(9))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_food_given_creator_will_soft_delete_clear_diet_refs_and_commit(mock_db: AsyncMock) -> None:
    """delete_food：建立者刪除一律軟刪除（L-069），釋放圖片引用並清空飲食紀錄引用（L-071），最後 commit。"""
    mock_db.commit = AsyncMock()
    food = _food_row(id=11, creator_id=1)
    food.image_file_id = 7
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=food)
    food_repo.has_forks = AsyncMock(return_value=False)
    svc = _svc(mock_db, food_repo)

    ok = await svc.delete_food(11, _token(1))

    assert ok is True
    assert food.deleted_at is not None
    assert food.image_file_id is None
    food_repo.delete.assert_not_awaited()
    food_repo.clear_diet_log_references.assert_awaited_once_with(11)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_food_given_admin_and_other_users_private_food_will_raise_access_denied(
    mock_db: AsyncMock,
) -> None:
    """Admin 不允許刪除其他使用者建立的「私人」食物（非公開根食物）。"""
    mock_db.commit = AsyncMock()

    # 調整：明確設定為私人食物 (is_public=False)
    food = _food_row(id=12, creator_id=2, is_public=False)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_repo)

    with pytest.raises(AccessDeniedError, match="您無權刪除此食物"):
        await svc.delete_food(12, _token(99, admin=True))

    food_repo.has_forks.assert_not_awaited()
    food_repo.delete.assert_not_awaited()
    food_repo.soft_delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_food_given_normal_user_and_other_users_food_will_raise_access_denied(
    mock_db: AsyncMock,
) -> None:
    """一般使用者（非 Admin）絕對無權刪除其他人建立的食物。"""
    mock_db.commit = AsyncMock()

    food = _food_row(id=12, creator_id=2)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=food)
    svc = _svc(mock_db, food_repo)

    # 調整：Token 改為一般使用者 (admin=False 或預設)
    with pytest.raises(AccessDeniedError, match="您無權刪除此食物"):
        await svc.delete_food(12, _token(99, admin=False))

    food_repo.has_forks.assert_not_awaited()
    food_repo.delete.assert_not_awaited()
    food_repo.soft_delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_food_given_creator_and_unused_public_will_soft_delete(
    mock_db: AsyncMock,
) -> None:
    """建立者刪除尚未產生 Fork 的 Public FoodItem：一律軟刪除並保留 tombstone。"""
    mock_db.commit = AsyncMock()

    food = _food_row(id=12, creator_id=2)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=food)
    food_repo.has_forks = AsyncMock(return_value=False)
    svc = _svc(mock_db, food_repo)

    assert await svc.delete_food(12, _token(2)) is True

    food_repo.has_forks.assert_awaited_once_with(12)
    assert food.deleted_at is not None
    food_repo.delete.assert_not_awaited()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_food_given_public_with_fork_will_soft_delete_and_preserve_source(
    mock_db: AsyncMock,
) -> None:
    """已有 Fork 的 Public FoodItem 只標記軟刪除，不執行 hard delete；updated_at 也要明確前進供 PWA sync 游標使用。"""
    mock_db.commit = AsyncMock()

    original_updated_at = datetime(2020, 1, 1, tzinfo=UTC)
    food = _food_row(id=13, creator_id=1, updated_at=original_updated_at)

    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=food)
    food_repo.has_forks = AsyncMock(return_value=True)
    food_repo.delete = AsyncMock()

    svc = _svc(mock_db, food_repo)

    assert await svc.delete_food(13, _token(1)) is True

    assert food.deleted_at is not None
    assert food.updated_at > original_updated_at
    food_repo.has_forks.assert_awaited_once_with(13)
    food_repo.delete.assert_not_awaited()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_same_uuid_committed_while_waiting_root_lock_will_return_existing_without_overwrite(
    mock_db: AsyncMock,
) -> None:
    """L-042：撞名分支鎖定 Public root 後命中同 key 的 Fork，直接回傳且不以本次 payload 覆寫。"""
    _stub_begin_nested(mock_db)
    public_root = _food_row(id=40, name="優格", brand=None, is_public=True)
    winner = _food_row(id=41, name="優格", brand=None, is_public=False, creator_id=1, parent_id=40)
    events: list[str] = []
    food_repo = AsyncMock(spec=FoodItemRepository)

    async def lookup(*_args: object) -> FoodItem | None:
        events.append("uuid")
        return winner if "lock" in events else None

    async def lock(record_id: int) -> FoodItem:
        assert record_id == 40
        events.append("lock")
        return public_root

    food_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=lookup)
    food_repo.get_public_by_name_and_brand = AsyncMock(return_value=public_root)
    food_repo.get_by_id_for_update = AsyncMock(side_effect=lock)
    svc = _svc(mock_db, food_repo)

    result = await svc.create_food(1, _minimal_create().model_copy(update={"name": "優格", "brand": None}))

    assert result.id == 41
    assert events == ["uuid", "lock", "uuid"]
    food_repo.update_instance.assert_not_awaited()
    food_repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_food_given_existing_fork_and_omitted_fields_will_not_overwrite_them_with_none(
    mock_db: AsyncMock,
) -> None:
    """S4：撞名且已有 Fork 時只覆寫實際送出的欄位；沒送的 sodium／sugar 等不會被清成 None。"""
    _stub_begin_nested(mock_db)
    mock_db.commit = AsyncMock()
    existing_public = _food_row(id=10, name="蛋", brand="品牌", is_public=True)
    existing_fork = _food_row(id=55, name="蛋", brand="品牌", is_public=False, creator_id=3, parent_id=10)
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    food_repo.get_public_by_name_and_brand = AsyncMock(return_value=existing_public)
    food_repo.get_by_id_for_update = AsyncMock(return_value=existing_public)
    food_repo.get_forked_item_for_update = AsyncMock(return_value=existing_fork)
    food_repo.update_instance = AsyncMock(return_value=existing_fork)
    food_repo.get_read_by_id_fresh = AsyncMock(return_value=existing_fork)
    svc = _svc(mock_db, food_repo)

    body = FoodCreate.model_validate(
        {
            "name": "蛋",
            "brand": "品牌",
            "serving_amount": "1",
            "serving_unit": "份",
            "total_servings": "1",
            "calories": "120",
            "protein": "1",
            "fat": "1",
            "carbohydrates": "1",
        }
    )
    await svc.create_food(3, body)

    sent = food_repo.update_instance.await_args[0][1]
    assert sent["calories"] == Decimal("120.0")
    assert "sodium" not in sent
    assert "sugar" not in sent
    assert "description" not in sent
