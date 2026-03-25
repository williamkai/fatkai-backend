# tests/services/test_food_item_service.py
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.models import FoodItem, User, UserRole
from app.schemas.food_item_schema import FoodCreate, FoodUpdate
from app.services.food_item_service import FoodItemService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(*, id: int = 1) -> User:
    role = UserRole(id=1, name="user", display_name="一般會員", is_default=True, permissions=[])
    user = User(
        id=id,
        user_uuid=str(uuid4()),
        email=f"user{id}@example.com",
        username=f"user{id}",
        password_hash="hashed",
        is_active=True,
        role_id=1,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    return user


def make_food(
    *,
    id: int = 1,
    creator_id: int = 1,
    is_public: bool = True,
    parent_id: int | None = None,
) -> FoodItem:
    food = FoodItem(
        id=id,
        name="大燕麥片",
        brand="桂格",
        creator_id=creator_id,
        last_editor_id=creator_id,
        is_public=is_public,
        parent_id=parent_id,
        calories=378.0,
        protein=13.0,
        fat=8.0,
        carbohydrates=67.0,
        serving_amount=100.0,
        serving_unit="g",
        total_servings=1.0,
    )
    return food


def make_food_create() -> FoodCreate:
    return FoodCreate(
        name="大燕麥片",
        brand="桂格",
        calories=378.0,
        protein=13.0,
        fat=8.0,
        carbohydrates=67.0,
    )


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(mock_repo: AsyncMock) -> FoodItemService:
    return FoodItemService(food_item_repo=mock_repo)


# ──────────────────────────────────────────────
#  get_food_by_id
# ──────────────────────────────────────────────


class TestGetFoodById:
    """FoodItemService.get_food_by_id — 查詢食物（含權限檢查）"""

    async def test_returns_public_food_to_any_user(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """公開食物任何人都可以查看"""
        food = make_food(is_public=True, creator_id=99)
        mock_repo.get_by_id.return_value = food
        user = make_user(id=1)

        result = await service.get_food_by_id(1, user)

        assert result.id == food.id

    async def test_returns_private_food_to_owner(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """私人食物只有建立者可以查看"""
        user = make_user(id=1)
        food = make_food(is_public=False, creator_id=1)
        mock_repo.get_by_id.return_value = food

        result = await service.get_food_by_id(1, user)

        assert result.id == food.id

    async def test_raises_when_food_not_found(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        mock_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="找不到該食物項目"):
            await service.get_food_by_id(999, make_user())

    async def test_raises_when_accessing_others_private_food(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """查看他人的私人食物應拋出 AccessDeniedError"""
        food = make_food(is_public=False, creator_id=99)
        mock_repo.get_by_id.return_value = food
        user = make_user(id=1)

        with pytest.raises(AccessDeniedError, match="您無權查看此私人食物"):
            await service.get_food_by_id(1, user)


# ──────────────────────────────────────────────
#  create_food
# ──────────────────────────────────────────────


class TestCreateFood:
    """FoodItemService.create_food — 建立食物"""

    async def test_creates_food_with_correct_metadata(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """建立的食物應包含 creator_id、last_editor_id、is_public=True、parent_id=None"""
        user = make_user(id=1)
        mock_repo.is_food_exists.return_value = False

        captured: dict = {}

        async def capture_create(data: dict) -> FoodItem:
            captured.update(data)
            return make_food(creator_id=1)

        mock_repo.create.side_effect = capture_create

        await service.create_food(user, make_food_create())

        assert captured["creator_id"] == 1
        assert captured["last_editor_id"] == 1
        assert captured["is_public"] is True
        assert captured["parent_id"] is None

    async def test_raises_when_duplicate_food_exists(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """相同名稱+品牌的食物已存在時應拋出 ConflictError"""
        mock_repo.is_food_exists.return_value = True

        with pytest.raises(ConflictError, match="相同名稱與品牌的食物已存在"):
            await service.create_food(make_user(), make_food_create())

        mock_repo.create.assert_not_called()


# ──────────────────────────────────────────────
#  update_food
# ──────────────────────────────────────────────


class TestUpdateFood:
    """FoodItemService.update_food — 更新食物"""

    async def test_updates_food_when_user_is_creator(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """建立者可以更新自己的食物，last_editor_id 應更新"""
        user = make_user(id=1)
        food = make_food(id=1, creator_id=1, is_public=True)
        updated_food = make_food(id=1, creator_id=1)
        mock_repo.get_by_id.return_value = food
        mock_repo.update.return_value = updated_food

        result = await service.update_food(1, user, FoodUpdate(name="新名稱"))

        assert result is updated_food
        update_data = mock_repo.update.call_args[0][1]
        assert update_data["last_editor_id"] == 1
        assert update_data["name"] == "新名稱"

    async def test_raises_when_user_is_not_creator(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """非建立者嘗試更新應拋出 AccessDeniedError"""
        user = make_user(id=1)
        # 公開食物是 wiki 模式：非建立者允許更新；因此用私有食物驗證拒絕邏輯
        food = make_food(id=1, creator_id=99, is_public=False)
        mock_repo.get_by_id.return_value = food

        # update_food 會先經 get_food_by_id 做「查看」權限檢查
        with pytest.raises(AccessDeniedError, match="您無權查看此私人食物"):
            await service.update_food(1, user, FoodUpdate(name="新名稱"))

        mock_repo.update.assert_not_called()

    async def test_raises_when_food_not_found(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        mock_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError):
            await service.update_food(999, make_user(), FoodUpdate(name="新名稱"))


# ──────────────────────────────────────────────
#  delete_food
# ──────────────────────────────────────────────


class TestDeleteFood:
    """FoodItemService.delete_food — 刪除食物"""

    async def test_deletes_food_when_user_is_creator(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        user = make_user(id=1)
        food = make_food(id=1, creator_id=1, is_public=True)
        mock_repo.get_by_id.return_value = food
        mock_repo.delete.return_value = True

        result = await service.delete_food(1, user)

        assert result is True
        mock_repo.delete.assert_called_once_with(1)

    async def test_raises_when_user_is_not_creator(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        user = make_user(id=1)
        food = make_food(id=1, creator_id=99, is_public=True)
        mock_repo.get_by_id.return_value = food

        with pytest.raises(AccessDeniedError, match="您無權刪除此食物"):
            await service.delete_food(1, user)

        mock_repo.delete.assert_not_called()

    async def test_raises_when_food_not_found(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        mock_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError):
            await service.delete_food(999, make_user())


# ──────────────────────────────────────────────
#  fork_food
# ──────────────────────────────────────────────


class TestForkFood:
    """FoodItemService.fork_food — Fork 食物（Snapshot 機制）"""

    async def test_returns_existing_private_food_directly(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """已是本人的私有食物，直接回傳不重複 fork"""
        user = make_user(id=1)
        food = make_food(id=1, creator_id=1, is_public=False)
        mock_repo.get_by_id.return_value = food

        result = await service.fork_food(1, user)

        assert result is food
        mock_repo.create.assert_not_called()

    async def test_returns_existing_fork_without_creating_new(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """已 fork 過的食物不應重複 fork"""
        user = make_user(id=1)
        original = make_food(id=1, creator_id=99, is_public=True)
        existing_fork = make_food(id=2, creator_id=1, is_public=False, parent_id=1)
        mock_repo.get_by_id.return_value = original
        mock_repo.get_forked_item.return_value = existing_fork

        result = await service.fork_food(1, user)

        assert result is existing_fork
        mock_repo.create.assert_not_called()

    async def test_creates_new_fork_from_public_food(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """第一次 fork 公開食物應建立新的私有副本"""
        user = make_user(id=1)
        original = make_food(id=1, creator_id=99, is_public=True)
        forked = make_food(id=2, creator_id=1, is_public=False, parent_id=1)
        mock_repo.get_by_id.return_value = original
        mock_repo.get_forked_item.return_value = None
        mock_repo.create.return_value = forked

        result = await service.fork_food(1, user)

        assert result is forked
        create_data = mock_repo.create.call_args[0][0]
        assert create_data["creator_id"] == 1
        assert create_data["is_public"] is False
        assert create_data["parent_id"] == 1

    async def test_forked_food_does_not_copy_excluded_fields(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        """fork 出的副本不應複製 id、creator_id、parent_id、is_public 等欄位"""
        user = make_user(id=1)
        original = make_food(id=1, creator_id=99, is_public=True)
        mock_repo.get_by_id.return_value = original
        mock_repo.get_forked_item.return_value = None
        mock_repo.create.return_value = make_food(id=2, creator_id=1, is_public=False)

        await service.fork_food(1, user)

        create_data = mock_repo.create.call_args[0][0]
        # 這些欄位必須被排除（由業務邏輯重設）
        assert "id" not in create_data
        assert "created_at" not in create_data
        assert "updated_at" not in create_data

    async def test_raises_when_food_not_found(
        self,
        service: FoodItemService,
        mock_repo: AsyncMock,
    ) -> None:
        mock_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError):
            await service.fork_food(999, make_user())
