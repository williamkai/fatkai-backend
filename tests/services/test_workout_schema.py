"""Workout schema 驗證單元測試（sets 上限）。"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import TypedDict

import pytest
from pydantic import ValidationError

from app.features.fitness.schemas.workout_schema import WorkoutSessionCreate, WorkoutSessionUpdate, WorkoutSetCreate
from app.shared.constants import WORKOUT_SETS_MAX_PER_SESSION

_START = datetime(2024, 1, 15, 9, 0, 0, tzinfo=UTC)


class _WorkoutSet(TypedDict):
    exercise_id: int
    reps: int
    weight: Decimal
    rpe: Decimal | None
    rest_seconds: int | None


def _workout_set() -> _WorkoutSet:
    return {
        "exercise_id": 1,
        "reps": 10,
        "weight": Decimal("50.0"),
        "rpe": None,
        "rest_seconds": None,
    }


@pytest.mark.unit
def test_workout_session_create_given_over_max_sets_will_raise_validation_error() -> None:
    """WorkoutSessionCreate：sets 超過上限應於 schema 層 422。"""
    sets = [WorkoutSetCreate(**_workout_set()) for _ in range(WORKOUT_SETS_MAX_PER_SESSION + 1)]
    with pytest.raises(ValidationError):
        WorkoutSessionCreate(title="測試", note=None, start_time=_START, end_time=None, sets=sets)


@pytest.mark.unit
def test_workout_session_create_given_max_sets_will_succeed() -> None:
    """WorkoutSessionCreate：恰好上限組數應通過驗證。"""
    sets = [WorkoutSetCreate(**_workout_set()) for _ in range(WORKOUT_SETS_MAX_PER_SESSION)]
    session = WorkoutSessionCreate(title="測試", note=None, start_time=_START, end_time=None, sets=sets)
    assert len(session.sets) == WORKOUT_SETS_MAX_PER_SESSION


@pytest.mark.unit
def test_workout_session_update_given_over_max_sets_will_raise_validation_error() -> None:
    """WorkoutSessionUpdate：sets 超過上限應於 schema 層 422。"""
    sets = [WorkoutSetCreate(**_workout_set()) for _ in range(WORKOUT_SETS_MAX_PER_SESSION + 1)]
    with pytest.raises(ValidationError):
        WorkoutSessionUpdate(title=None, note=None, start_time=None, end_time=None, sets=sets)


_DUP_UUID = "11111111-1111-1111-1111-111111111111"


def _sets_with_uuids(*uuids: str) -> list[dict[str, object]]:
    return [{"exercise_id": 1, "reps": 10, "weight": "50", "client_uuid": value} for value in uuids]


@pytest.mark.unit
def test_workout_session_create_given_duplicate_set_client_uuid_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="client_uuid 不可重複"):
        WorkoutSessionCreate.model_validate({"start_time": _START, "sets": _sets_with_uuids(_DUP_UUID, _DUP_UUID)})


@pytest.mark.unit
def test_workout_session_update_given_duplicate_set_client_uuid_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="client_uuid 不可重複"):
        WorkoutSessionUpdate.model_validate({"sets": _sets_with_uuids(_DUP_UUID, _DUP_UUID)})


@pytest.mark.unit
def test_workout_session_write_given_distinct_or_omitted_set_client_uuid_will_pass() -> None:
    created = WorkoutSessionCreate.model_validate(
        {"start_time": _START, "sets": _sets_with_uuids(_DUP_UUID, "22222222-2222-2222-2222-222222222222")}
    )
    generated = WorkoutSessionCreate.model_validate(
        {"start_time": _START, "sets": [{"exercise_id": 1, "reps": 1}, {"exercise_id": 1, "reps": 2}]}
    )
    no_sets = WorkoutSessionUpdate.model_validate({"title": "只改標題"})

    assert len(created.sets) == 2
    assert generated.sets[0].client_uuid != generated.sets[1].client_uuid
    assert no_sets.sets is None
