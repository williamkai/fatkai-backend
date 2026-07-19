"""Workout時間區間schema不變量測試。"""

import pytest
from pydantic import ValidationError

from app.features.fitness.schemas.workout_schema import WorkoutSessionCreate


@pytest.mark.unit
@pytest.mark.parametrize(
    ("end_time", "is_valid"),
    [
        ("2026-01-01T09:59:59Z", False),
        ("2026-01-01T10:00:00Z", True),
        ("2026-01-01T10:00:01Z", True),
    ],
)
def test_create_time_range_given_before_equal_after_will_match_contract(end_time: str, is_valid: bool) -> None:
    payload = {"start_time": "2026-01-01T10:00:00Z", "end_time": end_time}

    if not is_valid:
        with pytest.raises(ValidationError, match="end_time 不可早於 start_time"):
            WorkoutSessionCreate.model_validate(payload)
        return

    result = WorkoutSessionCreate.model_validate(payload)
    assert result.end_time is not None
