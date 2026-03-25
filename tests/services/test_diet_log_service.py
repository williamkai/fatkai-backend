# tests/services/test_diet_log_service.py
from datetime import UTC, date, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.constants import MealType
from app.core.exceptions.types import AccessDeniedError, NotFoundError
from app.models import DietLog, FoodItem, User, UserRole
from app.schemas.diet_log_schema import DietLogCreate, DietLogSummaryParams, DietLogUpdate
from app.services.diet_log_service import DietLogService
from app.services.food_item_service import FoodItemService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(*, id: int = 1, role_name: str = "user") -> User:
    role = UserRole(id=1, name=role_name, display_name="一般會員", is_default=True, permissions=[])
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


def make_food(*, id: int = 1, creator_id: int = 1, is_public: bool = False) -> FoodItem:
    return FoodItem(
        id=id,
        name="大燕麥片",
        brand="桂格",
        creator_id=creator_id,
        last_editor_id=creator_id,
        is_public=is_public,
        parent_id=None,
        calories=378.0,
        protein=13.0,
        fat=8.0,
        carbohydrates=67.0,
        sodium=50.0,
        serving_amount=100.0,
        serving_unit="g",
        total_servings=1.0,
    )


def make_log(
    *,
    id: int = 1,
    user_id: int = 1,
    serving_count: float = 1.0,
    food_item: FoodItem | None = None,
) -> DietLog:
    log = DietLog(
        id=id,
        user_id=user_id,
        food_item_id=1,
        meal_type=MealType.BREAKFAST.value,
        record_at=datetime.now(UTC),
        serving_count=serving_count,
        snapshot_food_name="大燕麥片",
        snapshot_brand="桂格",
        snapshot_unit="g",
        logged_calories=378.0,
        logged_protein=13.0,
        logged_fat=8.0,
        logged_carbs=67.0,
        logged_sodium=50.0,
    )
    log.food_item = food_item
    return log


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_diet_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_food_service() -> AsyncMock:
    return AsyncMock(spec=FoodItemService)


@pytest.fixture
def mock_db() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(mock_db: AsyncMock, mock_diet_repo: AsyncMock, mock_food_service: AsyncMock) -> DietLogService:
    return DietLogService(db=mock_db, diet_log_repo=mock_diet_repo, food_item_service=mock_food_service)


# ──────────────────────────────────────────────
#  _calculate_nutrients  (純邏輯，直接呼叫)
# ──────────────────────────────────────────────


class TestCalculateNutrients:
    """DietLogService._calculate_nutrients — 依份數計算總營養素"""

    def test_calculates_correct_values_for_one_serving(self, service: DietLogService) -> None:
        food = make_food()
        result = service._calculate_nutrients(1.0, food)

        assert result["logged_calories"] == 378.0
        assert result["logged_protein"] == 13.0
        assert result["logged_fat"] == 8.0
        assert result["logged_carbs"] == 67.0
        assert result["logged_sodium"] == 50.0

    def test_scales_nutrients_proportionally_for_multiple_servings(self, service: DietLogService) -> None:
        food = make_food()
        result = service._calculate_nutrients(2.5, food)

        assert result["logged_calories"] == 378.0 * 2.5
        assert result["logged_protein"] == 13.0 * 2.5

    def test_sodium_defaults_to_zero_when_food_has_no_sodium(self, service: DietLogService) -> None:
        """食物沒有 sodium 欄位時，應計算為 0"""
        food = make_food()
        food.sodium = None
        result = service._calculate_nutrients(1.0, food)

        assert result["logged_sodium"] == 0.0


# ──────────────────────────────────────────────
#  create_log
# ──────────────────────────────────────────────


class TestCreateLog:
    """DietLogService.create_log — 建立飲食紀錄（含 Fork 機制）"""

    async def test_forks_food_and_creates_log_with_snapshot(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
        mock_food_service: AsyncMock,
    ) -> None:
        """應先 fork 食物，再建立含快照資料的紀錄"""
        user = make_user()
        forked_food = make_food(id=2, creator_id=1, is_public=False)
        mock_food_service.fork_food.return_value = forked_food

        captured: dict = {}

        async def capture_create(data: dict) -> DietLog:
            captured.update(data)
            return make_log(food_item=forked_food)

        mock_diet_repo.create.side_effect = capture_create

        await service.create_log(user, DietLogCreate(food_item_id=1, serving_count=1.5, meal_type=MealType.BREAKFAST))

        mock_food_service.fork_food.assert_called_once_with(1, user)
        assert captured["food_item_id"] == forked_food.id
        assert captured["snapshot_food_name"] == forked_food.name
        assert captured["snapshot_brand"] == forked_food.brand
        assert captured["user_id"] == user.id

    async def test_calculates_nutrients_based_on_serving_count(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
        mock_food_service: AsyncMock,
    ) -> None:
        """營養素計算應以 serving_count 為乘數"""
        user = make_user()
        food = make_food()
        mock_food_service.fork_food.return_value = food

        captured: dict = {}

        async def capture_create(data: dict) -> DietLog:
            captured.update(data)
            return make_log()

        mock_diet_repo.create.side_effect = capture_create

        await service.create_log(user, DietLogCreate(food_item_id=1, serving_count=2.0, meal_type=MealType.LUNCH))

        assert captured["logged_calories"] == food.calories * 2.0
        assert captured["logged_protein"] == food.protein * 2.0


# ──────────────────────────────────────────────
#  create_logs_batch
# ──────────────────────────────────────────────


class TestCreateLogsBatch:
    """DietLogService.create_logs_batch — 批量建立飲食紀錄"""

    async def test_creates_all_logs_in_order(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
        mock_food_service: AsyncMock,
    ) -> None:
        user = make_user()
        mock_food_service.fork_food.return_value = make_food()
        mock_diet_repo.create.side_effect = lambda data: make_log()

        items = [
            DietLogCreate(food_item_id=1, serving_count=1.0, meal_type=MealType.BREAKFAST),
            DietLogCreate(food_item_id=2, serving_count=1.5, meal_type=MealType.BREAKFAST),
        ]
        result = await service.create_logs_batch(user, items)

        assert len(result) == 2
        assert mock_food_service.fork_food.call_count == 2


# ──────────────────────────────────────────────
#  get_daily_summary
# ──────────────────────────────────────────────


class TestGetDailySummary:
    """DietLogService.get_daily_summary — 取得區間飲食統計"""

    async def test_returns_correct_totals_from_logs(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
    ) -> None:
        """各項總計應為所有紀錄的加總"""
        log1 = make_log(serving_count=1.0)
        log2 = make_log(serving_count=1.0)
        mock_diet_repo.get_logs_by_range_unpaginated.return_value = [log1, log2]

        params = DietLogSummaryParams(start_date=date(2026, 1, 1), end_date=date(2026, 1, 7))
        result = await service.get_daily_summary(1, params)

        assert result.total_calories == log1.logged_calories + log2.logged_calories
        assert result.total_protein == log1.logged_protein + log2.logged_protein
        assert result.record_count == 2

    async def test_returns_zero_totals_when_no_logs(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
    ) -> None:
        mock_diet_repo.get_logs_by_range_unpaginated.return_value = []

        params = DietLogSummaryParams(start_date=date(2026, 1, 1), end_date=date(2026, 1, 7))
        result = await service.get_daily_summary(1, params)

        assert result.total_calories == 0
        assert result.record_count == 0


# ──────────────────────────────────────────────
#  update_log
# ──────────────────────────────────────────────


class TestUpdateLog:
    """DietLogService.update_log — 更新飲食紀錄"""

    async def test_recalculates_nutrients_when_serving_count_changes(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
        mock_food_service: AsyncMock,
    ) -> None:
        """修改份數時應依關聯食物重算營養素"""
        food = make_food()
        log = make_log(user_id=1, serving_count=1.0, food_item=food)
        mock_diet_repo.get_by_id.return_value = log
        mock_diet_repo.update.return_value = log
        # update_log 會改用 get_food_by_id(log.food_item_id) 重新計算
        mock_food_service.get_food_by_id.return_value = food

        await service.update_log(1, make_user(id=1), DietLogUpdate(serving_count=2.0))

        update_data = mock_diet_repo.update.call_args[0][1]
        assert update_data["logged_calories"] == food.calories * 2.0

    async def test_scales_nutrients_by_ratio_when_food_deleted(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
        mock_food_service: AsyncMock,
    ) -> None:
        """食物已被刪除（food_item=None）時，應按比例縮放"""
        log = make_log(user_id=1, serving_count=1.0, food_item=None)
        # DB 端「食物被刪除後」會把 diet_logs.food_item_id 變成 NULL
        log.food_item_id = None
        mock_diet_repo.get_by_id.return_value = log
        mock_diet_repo.update.return_value = log

        await service.update_log(1, make_user(id=1), DietLogUpdate(serving_count=2.0))

        update_data = mock_diet_repo.update.call_args[0][1]
        assert update_data["logged_calories"] == log.logged_calories * 2.0

    async def test_raises_when_log_not_found(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
    ) -> None:
        mock_diet_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="找不到該飲食紀錄"):
            await service.update_log(999, make_user(), DietLogUpdate(meal_type=MealType.LUNCH))

    async def test_raises_when_user_is_not_owner(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
    ) -> None:
        log = make_log(user_id=99)
        mock_diet_repo.get_by_id.return_value = log

        with pytest.raises(AccessDeniedError, match="無權修改此紀錄"):
            await service.update_log(1, make_user(id=1), DietLogUpdate(meal_type=MealType.LUNCH))

    async def test_admin_can_update_others_log(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
    ) -> None:
        log = make_log(user_id=1)
        mock_diet_repo.get_by_id.return_value = log
        mock_diet_repo.update.return_value = log

        await service.update_log(1, make_user(id=2, role_name="admin"), DietLogUpdate(meal_type=MealType.LUNCH))

        mock_diet_repo.update.assert_called_once()


# ──────────────────────────────────────────────
#  delete_log
# ──────────────────────────────────────────────


class TestDeleteLog:
    """DietLogService.delete_log — 刪除飲食紀錄"""

    async def test_deletes_own_log_successfully(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
    ) -> None:
        log = make_log(user_id=1)
        mock_diet_repo.get_by_id.return_value = log
        mock_diet_repo.delete.return_value = True

        result = await service.delete_log(1, make_user(id=1))

        assert result is True
        mock_diet_repo.delete.assert_called_once_with(1)

    async def test_raises_when_log_not_found(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
    ) -> None:
        mock_diet_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError):
            await service.delete_log(999, make_user())

    async def test_raises_when_user_is_not_owner(
        self,
        service: DietLogService,
        mock_diet_repo: AsyncMock,
    ) -> None:
        log = make_log(user_id=99)
        mock_diet_repo.get_by_id.return_value = log

        with pytest.raises(AccessDeniedError, match="無權刪除此紀錄"):
            await service.delete_log(1, make_user(id=1))
