"""餐次備料量寫入時的唯一約束衝突（issue #19 情境 6）。"""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError, DatabaseError
from app.features.restaurant.models import MealSession, MenuItem
from app.features.restaurant.repositories import (
    CartRepository,
    MealSessionItemRepository,
    MealSessionRepository,
    MenuItemRepository,
)
from app.features.restaurant.schemas.meal_session_item_schema import MealSessionItemCreate
from app.features.restaurant.services import MealSessionItemService
from app.shared.constants import MealSessionStatus

pytestmark = pytest.mark.unit


async def test_add_meal_session_item_given_unique_violation_will_raise_conflict(mock_db: AsyncMock) -> None:
    session_repo = AsyncMock(spec=MealSessionRepository)
    menu_repo = AsyncMock(spec=MenuItemRepository)
    item_repo = AsyncMock(spec=MealSessionItemRepository)
    meal_session = AsyncMock(spec=MealSession)
    meal_session.status = MealSessionStatus.DRAFT
    menu_item = AsyncMock(spec=MenuItem)
    menu_item.is_active = True
    session_repo.get_by_id_for_update.return_value = meal_session
    menu_repo.get_by_id_for_update.return_value = menu_item
    item_repo.exists_for_menu_item.return_value = False
    item_repo.count_for_session.return_value = 0
    error = DatabaseError()
    error.__cause__ = IntegrityError("INSERT", {}, Exception("duplicate key"))
    item_repo.create.side_effect = error
    service = MealSessionItemService(mock_db, session_repo, menu_repo, item_repo, AsyncMock(spec=CartRepository))

    with pytest.raises(ConflictError, match="這道菜色已在此訂購餐次中"):
        await service.add_meal_session_item(1, MealSessionItemCreate(menu_item_id=2, capacity=30))

    item_repo.exists_for_menu_item.assert_awaited_once_with(1, 2)
    item_repo.create.assert_awaited_once()
    mock_db.commit.assert_not_called()
