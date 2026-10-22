from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from app.features.fitness.constants import FITNESS_INTEGER_MAX
from app.features.fitness.schemas.workout_schema import (
    WorkoutAggregationParams,
    WorkoutSessionRead,
    WorkoutSetCreate,
)


@pytest.mark.unit
def test_workout_set_schema_given_roundable_exact_capacity_will_normalize_and_accept() -> None:
    parsed = WorkoutSetCreate.model_validate(
        {
            "exercise_id": 1,
            "weight": "999999.994",
            "reps": FITNESS_INTEGER_MAX,
            "rpe": "8.55",
            "rest_seconds": FITNESS_INTEGER_MAX,
        }
    )

    assert parsed.weight == Decimal("999999.99")
    assert parsed.rpe == Decimal("8.6")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "payload"),
    [
        (WorkoutSetCreate, {"exercise_id": 1, "weight": "999999.995", "reps": 1}),
        (WorkoutSetCreate, {"exercise_id": 1, "weight": 0, "reps": FITNESS_INTEGER_MAX + 1}),
        (WorkoutSetCreate, {"exercise_id": 1, "weight": 0, "reps": 1, "rest_seconds": FITNESS_INTEGER_MAX + 1}),
        (WorkoutSetCreate, {"exercise_id": FITNESS_INTEGER_MAX + 1, "weight": 0, "reps": 1}),
        (
            WorkoutAggregationParams,
            {"start_date": "2026-01-01", "end_date": "2026-01-31", "min_weight_thresholds": {"1": -1}},
        ),
    ],
)
def test_fitness_write_schema_given_value_beyond_database_capacity_will_reject(
    schema: type[BaseModel],
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate(payload)


@pytest.mark.unit
def test_workout_dashboard_threshold_given_two_decimal_value_will_preserve_decimal() -> None:
    parsed = WorkoutAggregationParams.model_validate(
        {
            "start_date": "2026-01-01",
            "end_date": "2026-01-31",
            "min_weight_thresholds": {"1": "22.55", "2": "22.555"},
        }
    )

    assert parsed.min_weight_thresholds == {1: Decimal("22.55"), 2: Decimal("22.56")}


@pytest.mark.unit
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_workout_dashboard_threshold_given_non_finite_value_will_reject(value: str) -> None:
    with pytest.raises(ValidationError):
        WorkoutAggregationParams.model_validate(
            {
                "start_date": "2026-01-01",
                "end_date": "2026-01-31",
                "min_weight_thresholds": {"1": value},
            }
        )


@pytest.mark.unit
def test_workout_session_read_given_json_schema_will_declare_total_volume_as_number() -> None:
    # computed_field 回傳型別必須是 ApiDecimal，否則 OpenAPI 寫 string、實際序列化卻是數字
    schema = WorkoutSessionRead.model_json_schema(mode="serialization")

    assert schema["properties"]["total_volume"]["type"] == "number"
