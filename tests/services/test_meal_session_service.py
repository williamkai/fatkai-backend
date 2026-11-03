"""訂購餐次預檢後撞到部分唯一索引時轉成 409（issue #18 情境 5）。"""

from datetime import datetime, time, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError, DatabaseError
from app.features.restaurant.repositories import CartRepository, MealSessionItemRepository, MealSessionRepository
from app.features.restaurant.schemas.meal_session_schema import MealSessionCreate
from app.features.restaurant.services import MealSessionService
from app.shared.constants import MealType
from app.utils.date_utils import TPE_TZ, today_tpe

pytestmark = pytest.mark.unit


def _meal_session_create() -> MealSessionCreate:
    day = today_tpe() + timedelta(days=3)
    return MealSessionCreate(
        service_date=day,
        meal_type=MealType.LUNCH,
        order_cutoff_at=datetime.combine(day, time(10, 30), tzinfo=TPE_TZ),
        pickup_start_at=datetime.combine(day, time(11, 30), tzinfo=TPE_TZ),
        pickup_end_at=datetime.combine(day, time(13, 30), tzinfo=TPE_TZ),
    )


async def test_create_meal_session_given_unique_index_violation_will_raise_conflict(mock_db: AsyncMock) -> None:
    error = DatabaseError()
    error.__cause__ = IntegrityError("INSERT", {}, Exception("duplicate key"))
    repo = AsyncMock(spec=MealSessionRepository)
    repo.is_slot_taken.return_value = False
    repo.create.side_effect = error
    service = MealSessionService(
        session=mock_db,
        meal_session_repo=repo,
        meal_session_item_repo=AsyncMock(spec=MealSessionItemRepository),
        cart_repo=AsyncMock(spec=CartRepository),
    )

    with pytest.raises(ConflictError, match="這個供餐日已有相同餐別的訂購餐次"):
        await service.create_meal_session(_meal_session_create())

    repo.is_slot_taken.assert_awaited_once()
    repo.create.assert_awaited_once()
    mock_db.commit.assert_not_called()
