# tests/services/test_life_calculator_person_service.py
"""LifeCalculatorPersonService 單元測試（Repository 以 mock 取代）。

聚焦本輪修復：delete_person 需一併解除已綁定目標的 person_id（M-07），
update_person 改用 update_instance 避免重複 SELECT（L-08）。
"""

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import BusinessError, NotFoundError
from app.features.life_calculator.constants import LIFE_CALCULATOR_PEOPLE_MAX_PER_USER
from app.features.life_calculator.repositories import LifeCalculatorPersonRepository, LifeGoalRepository
from app.features.life_calculator.schemas.life_calculator_person_schema import (
    LifeCalculatorPersonCreate,
    LifeCalculatorPersonUpdate,
)
from app.features.life_calculator.services.life_calculator_person_service import LifeCalculatorPersonService
from app.shared.constants import Gender
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc


def _token(user_id: int = 1) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name="user", active_modules=[])


def _person(*, id: int = 1, user_id: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        id=id,
        user_id=user_id,
        client_uuid=uuid4(),
        relation_label="媽媽",
        birthday=date(1970, 1, 1),
        gender="F",
        expected_age=None,
        updated_at=now_utc(),
    )


def _svc(
    mock_db: AsyncMock, person_repo: AsyncMock | None = None, goal_repo: AsyncMock | None = None
) -> LifeCalculatorPersonService:
    return LifeCalculatorPersonService(
        session=mock_db,
        person_repo=person_repo or AsyncMock(spec=LifeCalculatorPersonRepository),
        goal_repo=goal_repo or AsyncMock(spec=LifeGoalRepository),
    )


# ── delete_person ────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_person_given_owned_person_will_unbind_goals_before_commit(mock_db: AsyncMock) -> None:
    person_repo = AsyncMock(spec=LifeCalculatorPersonRepository)
    person_repo.get_owned_by_id = AsyncMock(return_value=_person(id=7, user_id=1))
    person_repo.soft_delete = AsyncMock(return_value=True)
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    goal_repo.unbind_person = AsyncMock(return_value=None)
    svc = _svc(mock_db, person_repo, goal_repo)

    result = await svc.delete_person(7, _token(1))

    person_repo.soft_delete.assert_awaited_once_with(7)
    goal_repo.unbind_person.assert_awaited_once_with(7)
    mock_db.commit.assert_awaited_once()
    assert result is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_person_given_not_owner_will_raise_not_found_and_not_unbind(mock_db: AsyncMock) -> None:
    person_repo = AsyncMock(spec=LifeCalculatorPersonRepository)
    person_repo.get_owned_by_id = AsyncMock(return_value=None)
    goal_repo = AsyncMock(spec=LifeGoalRepository)
    svc = _svc(mock_db, person_repo, goal_repo)

    with pytest.raises(NotFoundError, match="找不到該追蹤對象"):
        await svc.delete_person(7, _token(1))

    person_repo.get_owned_by_id.assert_awaited_once_with(7, 1)
    goal_repo.unbind_person.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_person_given_missing_person_will_raise_not_found(mock_db: AsyncMock) -> None:
    person_repo = AsyncMock(spec=LifeCalculatorPersonRepository)
    person_repo.get_owned_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, person_repo)

    with pytest.raises(NotFoundError):
        await svc.delete_person(7, _token(1))


# ── update_person ────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_person_given_owned_person_will_reuse_loaded_instance(mock_db: AsyncMock) -> None:
    person_repo = AsyncMock(spec=LifeCalculatorPersonRepository)
    loaded = _person(id=3, user_id=1)
    person_repo.get_owned_by_id = AsyncMock(return_value=loaded)
    updated = _person(id=3, user_id=1)
    updated.relation_label = "阿公"
    person_repo.update_instance = AsyncMock(return_value=updated)
    svc = _svc(mock_db, person_repo)

    update = LifeCalculatorPersonUpdate(
        relation_label="阿公", birthday=date(1950, 1, 1), gender=Gender.MALE, expected_age=85
    )
    result = await svc.update_person(3, _token(1), update)

    person_repo.update_instance.assert_awaited_once_with(loaded, update.model_dump(exclude_unset=True))
    person_repo.update.assert_not_called()
    mock_db.commit.assert_awaited_once()
    assert result.relation_label == "阿公"


# ── create_person ────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_person_given_limit_reached_will_raise_business_error_and_not_write(
    mock_db: AsyncMock,
) -> None:
    """L-12：清單 API 不分頁，建立端以每人上限保證回應有界。"""
    person_repo = AsyncMock(spec=LifeCalculatorPersonRepository)
    person_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    person_repo.count_by_user = AsyncMock(return_value=LIFE_CALCULATOR_PEOPLE_MAX_PER_USER)
    svc = _svc(mock_db, person_repo)

    with pytest.raises(BusinessError):
        await svc.create_person(
            1,
            LifeCalculatorPersonCreate(
                relation_label="多一位", birthday=date(1990, 1, 1), gender=None, expected_age=None
            ),
        )

    person_repo.create.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_person_given_same_client_uuid_will_skip_limit_check_and_return_existing(
    mock_db: AsyncMock,
) -> None:
    """冪等重送在上限檢查之前短路：即使已達上限，重送同一 client_uuid 仍回既有資源。"""
    person_repo = AsyncMock(spec=LifeCalculatorPersonRepository)
    existing = _person(id=3, user_id=1)
    person_repo.get_by_user_and_client_uuid = AsyncMock(return_value=existing)
    person_repo.count_by_user = AsyncMock(return_value=LIFE_CALCULATOR_PEOPLE_MAX_PER_USER)
    svc = _svc(mock_db, person_repo)

    result = await svc.create_person(
        1, LifeCalculatorPersonCreate(relation_label="媽媽", birthday=date(1970, 1, 1), gender=None, expected_age=None)
    )

    assert result.id == 3
    person_repo.count_by_user.assert_not_called()
