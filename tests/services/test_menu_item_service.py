"""Menu Item Service：預檢通過後撞到名稱唯一索引（並行新增）時轉成 409（issue #16 情境 6）。"""

from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError, DatabaseError
from app.features.restaurant.repositories import MealSessionItemRepository, MenuItemRepository
from app.features.restaurant.schemas.menu_item_schema import MenuItemCreate
from app.features.restaurant.services import MenuItemService

pytestmark = pytest.mark.unit


def _unique_violation() -> DatabaseError:
    error = DatabaseError()
    error.__cause__ = IntegrityError("INSERT", {}, Exception("duplicate key"))
    return error


def _menu_item_create() -> MenuItemCreate:
    return MenuItemCreate(
        name="雞腿便當",
        price=120,
        calories=Decimal("650.5"),
        protein=Decimal("32.25"),
        fat=Decimal("20.5"),
        carbohydrates=Decimal("80.75"),
        sodium=Decimal("900"),
    )


async def test_create_menu_item_given_unique_index_violation_will_raise_conflict(mock_db: AsyncMock) -> None:
    repo = AsyncMock(spec=MenuItemRepository)
    repo.is_name_taken.return_value = False
    repo.create.side_effect = _unique_violation()
    service = MenuItemService(
        session=mock_db, menu_item_repo=repo, meal_session_item_repo=AsyncMock(spec=MealSessionItemRepository)
    )

    with pytest.raises(ConflictError, match="已有同名菜色"):
        await service.create_menu_item(_menu_item_create())

    mock_db.commit.assert_not_called()
