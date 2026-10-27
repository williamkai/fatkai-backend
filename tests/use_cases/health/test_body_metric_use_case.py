from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError
from app.features.health.schemas.body_metric_schema import BodyMetricCreate, BodyMetricUpdate
from app.features.health.services import BodyMetricService
from app.features.user.models import User
from app.features.user.repositories import UserRepository
from app.shared.constants import BodyGoalType, Gender, RoleName
from app.shared.security import TokenUser
from app.use_cases.health.body_metric_use_case import BodyMetricUseCase


def _user() -> User:
    profile = SimpleNamespace(
        gender=Gender.MALE.value,
        birthday=date(1990, 1, 1),
        goal_type=BodyGoalType.CUT.value,
        calorie_offset=-300,
    )
    return cast(User, SimpleNamespace(profile=profile))


def _metric_log(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "id": 7,
        "client_uuid": uuid4(),
        "record_date": date(2026, 7, 19),
        "weight": Decimal("70"),
        "height": Decimal("175"),
        "body_fat": None,
        "activity_level": "moderate",
        "bmr": Decimal("1650"),
        "tdee": Decimal("2500"),
        "goal_type": BodyGoalType.CUT,
        "calorie_offset": -300,
        "target_calories": Decimal("2200"),
        "updated_at": datetime(2026, 7, 19, tzinfo=UTC),
        "deleted_at": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _token() -> TokenUser:
    return TokenUser(user_id=3, user_uuid="u", jti="j", role_name=RoleName.USER, active_modules=[])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_profile_will_map_call_uncommitted_and_commit_once() -> None:
    session = AsyncMock(spec=AsyncSession)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(return_value=_user())
    service = AsyncMock(spec=BodyMetricService)
    service._create_log_uncommitted = AsyncMock(return_value=_metric_log())
    body = BodyMetricCreate.model_validate({"record_date": "2026-07-19", "weight": 70})

    result = await BodyMetricUseCase(session, user_repo, service).create_log(3, body)

    profile = service._create_log_uncommitted.await_args.args[1]
    assert (profile.gender, profile.goal_type, profile.calorie_offset) == (Gender.MALE, BodyGoalType.CUT, -300)
    session.commit.assert_awaited_once()
    assert result.id == 7


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_log_given_user_id_will_call_uncommitted_and_commit_once() -> None:
    session = AsyncMock(spec=AsyncSession)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(return_value=_user())
    service = AsyncMock(spec=BodyMetricService)
    service._update_log_uncommitted = AsyncMock(return_value=_metric_log(weight=Decimal("71")))
    body = BodyMetricUpdate.model_validate({"weight": 71})

    result = await BodyMetricUseCase(session, user_repo, service).update_log(7, _token(), body)

    assert service._update_log_uncommitted.await_args.args[:2] == (7, 3)
    session.commit.assert_awaited_once()
    assert result.weight == Decimal("71")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_log_given_service_error_will_not_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(return_value=_user())
    service = AsyncMock(spec=BodyMetricService)
    service._create_log_uncommitted = AsyncMock(side_effect=BusinessError(message="測量日期不可早於生日"))
    body = BodyMetricCreate.model_validate({"record_date": "2026-07-19", "weight": 70})

    with pytest.raises(BusinessError, match="測量日期不可早於生日"):
        await BodyMetricUseCase(session, user_repo, service).create_log(3, body)

    session.commit.assert_not_awaited()
