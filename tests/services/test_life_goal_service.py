# tests/services/test_life_goal_service.py
"""LifeGoalService 單元測試（Repository 以 mock 取代）。

聚焦本輪修復：update_goal 改用 update_instance 重用已載入的 ORM 實例，
避免重複 SELECT（L-08）。
"""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import BusinessError, NotFoundError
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
    goal_repo.get_owned_by_id_for_update = AsyncMock(return_value=loaded)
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
    goal_repo.get_owned_by_id_for_update = AsyncMock(return_value=None)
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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_goal_given_not_owner_will_raise_not_found_and_not_commit(mock_db: AsyncMock) -> None:
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    goal_repo.get_owned_by_id_for_update = AsyncMock(return_value=None)
    svc = _svc(mock_db, goal_repo)

    with pytest.raises(NotFoundError, match="找不到該目標"):
        payload: dict[str, Any] = {"title": "改別人的目標"}
        await svc.update_goal(5, _token(1), LifeGoalUpdate(**payload))

    goal_repo.get_owned_by_id_for_update.assert_awaited_once_with(5, 1)
    goal_repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_goal_given_not_owner_will_raise_not_found(mock_db: AsyncMock) -> None:
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    goal_repo.get_owned_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, goal_repo)

    with pytest.raises(NotFoundError, match="找不到該目標"):
        await svc.delete_goal(5, _token(1))

    goal_repo.get_owned_by_id.assert_awaited_once_with(5, 1)
    goal_repo.soft_delete.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_goal_given_first_quantify_without_current_and_step_will_fill_defaults(
    mock_db: AsyncMock,
) -> None:
    """L-10：原本不量化的目標只帶 target_quantity 時，補 current_quantity=0／quantity_step=1。"""
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    loaded = _goal(id=5, user_id=1)
    goal_repo.get_owned_by_id_for_update = AsyncMock(return_value=loaded)
    goal_repo.update_instance = AsyncMock(return_value=loaded)
    svc = _svc(mock_db, goal_repo)

    payload: dict[str, Any] = {"target_quantity": 100}
    await svc.update_goal(5, _token(1), LifeGoalUpdate(**payload))

    goal_repo.update_instance.assert_awaited_once_with(
        loaded, {"target_quantity": 100, "current_quantity": 0, "quantity_step": 1}
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_goal_given_already_quantified_will_not_override_existing_progress(
    mock_db: AsyncMock,
) -> None:
    """已量化的目標只改 target_quantity 時，不得把 DB 既有的 current_quantity／quantity_step 蓋成預設值。"""
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    loaded = _goal(id=5, user_id=1)
    loaded.target_quantity = 100
    loaded.current_quantity = 40
    loaded.quantity_step = 5
    goal_repo.get_owned_by_id_for_update = AsyncMock(return_value=loaded)
    goal_repo.update_instance = AsyncMock(return_value=loaded)
    svc = _svc(mock_db, goal_repo)

    payload: dict[str, Any] = {"target_quantity": 200}
    await svc.update_goal(5, _token(1), LifeGoalUpdate(**payload))

    goal_repo.update_instance.assert_awaited_once_with(loaded, {"target_quantity": 200})


def _quantified_goal() -> SimpleNamespace:
    goal = _goal(id=5, user_id=1)
    goal.target_quantity = 100
    goal.current_quantity = 40
    goal.quantity_unit = "頁"
    goal.quantity_step = 5
    return goal


@pytest.mark.parametrize(
    ("loaded", "payload"),
    [
        (_quantified_goal(), {"current_quantity": None}),
        (_quantified_goal(), {"quantity_step": None}),
        (_goal(id=5, user_id=1), {"current_quantity": 5}),
        (_goal(id=5, user_id=1), {"quantity_unit": "頁"}),
        (_goal(id=5, user_id=1), {"quantity_step": 2}),
    ],
    ids=[
        "quantified-clear-current",
        "quantified-clear-step",
        "unquantified-set-current",
        "unquantified-set-unit",
        "unquantified-set-step",
    ],
)
@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_goal_given_partial_quantity_fields_that_break_invariant_will_raise_business_error(
    mock_db: AsyncMock, loaded: SimpleNamespace, payload: dict[str, Any]
) -> None:
    """M-011：合併 DB 現值後，target 為 null 時其餘量化欄位須為 null；非 null 時 current／step 不可清空。"""
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    goal_repo.get_owned_by_id_for_update = AsyncMock(return_value=loaded)
    svc = _svc(mock_db, goal_repo)

    with pytest.raises(BusinessError):
        await svc.update_goal(5, _token(1), LifeGoalUpdate(**payload))

    goal_repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_awaited()
