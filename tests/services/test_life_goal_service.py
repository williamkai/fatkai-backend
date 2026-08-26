# tests/services/test_life_goal_service.py
"""LifeGoalService 單元測試（Repository 以 mock 取代）。

聚焦本輪修復：update_goal 改用 update_instance 重用已載入的 ORM 實例，
避免重複 SELECT（L-08）。
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import NotFoundError
from app.features.life_calculator.repositories import LifeCalculatorPersonRepository, LifeGoalRepository
from app.features.life_calculator.schemas.life_goal_schema import LifeGoalUpdate
from app.features.life_calculator.services.life_goal_service import LifeGoalService
from app.shared.constants import LifeGoalStatus
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc


def _token(user_id: int = 1) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name="user", active_modules=[])


def _goal(*, id: int = 1, user_id: int = 1, person_id: int | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=id,
        user_id=user_id,
        client_uuid=uuid4(),
        person_id=person_id,
        title="背 10000 個單字",
        target_date=None,
        status=LifeGoalStatus.NOT_STARTED.value,
        note=None,
        target_quantity=None,
        current_quantity=None,
        quantity_unit=None,
        quantity_step=None,
        updated_at=now_utc(),
    )


def _svc(
    mock_db: AsyncMock, goal_repo: AsyncMock | None = None, person_repo: AsyncMock | None = None
) -> LifeGoalService:
    return LifeGoalService(
        session=mock_db,
        goal_repo=goal_repo or AsyncMock(spec=LifeGoalRepository),
        person_repo=person_repo or AsyncMock(spec=LifeCalculatorPersonRepository),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_goal_given_owned_goal_will_reuse_loaded_instance(mock_db: AsyncMock) -> None:
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    loaded = _goal(id=5, user_id=1)
    goal_repo.get_by_id = AsyncMock(return_value=loaded)
    updated = _goal(id=5, user_id=1)
    updated.status = LifeGoalStatus.DONE.value
    goal_repo.update_instance = AsyncMock(return_value=updated)
    svc = _svc(mock_db, goal_repo)

    update = LifeGoalUpdate(
        person_id=None,
        title="背 10000 個單字",
        target_date=None,
        status=LifeGoalStatus.DONE,
        note=None,
        target_quantity=None,
        current_quantity=None,
        quantity_unit=None,
        quantity_step=None,
    )
    result = await svc.update_goal(5, _token(1), update)

    goal_repo.update_instance.assert_awaited_once_with(loaded, update.model_dump(exclude_unset=True))
    goal_repo.update.assert_not_called()
    mock_db.commit.assert_awaited_once()
    assert result.status == LifeGoalStatus.DONE.value


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_goal_given_missing_goal_will_raise_not_found(mock_db: AsyncMock) -> None:
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    goal_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, goal_repo)

    with pytest.raises(NotFoundError):
        await svc.update_goal(
            5,
            _token(1),
            LifeGoalUpdate(
                person_id=None,
                title="背 10000 個單字",
                target_date=None,
                status=LifeGoalStatus.DONE,
                note=None,
                target_quantity=None,
                current_quantity=None,
                quantity_unit=None,
                quantity_step=None,
            ),
        )
