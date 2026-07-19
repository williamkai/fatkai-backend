import pytest
from pydantic import ValidationError

from app.features.fitness.schemas.workout_schema import WorkoutAggregationParams

_BASE = {"start_date": "2026-07-01", "end_date": "2026-07-31"}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field_name", "values"),
    (
        ("session_titles", [f"訓練{index}" for index in range(101)]),
        ("exercise_parts", [f"部位{index}" for index in range(101)]),
        ("exercise_ids", list(range(1, 102))),
        ("min_weight_thresholds", {str(index): 1 for index in range(1, 102)}),
    ),
)
def test_dashboard_filter_given_more_than_one_hundred_items_will_reject(
    field_name: str,
    values: object,
) -> None:
    with pytest.raises(ValidationError):
        WorkoutAggregationParams.model_validate(_BASE | {field_name: values})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field_name", "values"),
    (
        ("session_titles", [f"訓練{index}" for index in range(100)]),
        ("exercise_parts", [f"部位{index}" for index in range(100)]),
        ("exercise_ids", list(range(1, 101))),
        ("min_weight_thresholds", {str(index): 1 for index in range(1, 101)}),
    ),
)
def test_dashboard_filter_given_one_hundred_items_will_accept(field_name: str, values: object) -> None:
    result = WorkoutAggregationParams.model_validate(_BASE | {field_name: values})

    assert len(getattr(result, field_name)) == 100


@pytest.mark.unit
def test_dashboard_filter_given_duplicate_lists_will_deduplicate_before_limit() -> None:
    result = WorkoutAggregationParams.model_validate(
        _BASE
        | {
            "session_titles": ["固定訓練"] * 101,
            "exercise_parts": ["胸"] * 101,
            "exercise_ids": [1] * 101,
        }
    )

    assert result.session_titles == ["固定訓練"]
    assert result.exercise_parts == ["胸"]
    assert result.exercise_ids == [1]


@pytest.mark.unit
@pytest.mark.parametrize(("field_name", "value"), (("session_titles", "x" * 101), ("exercise_parts", "x" * 51)))
def test_dashboard_filter_given_string_beyond_database_capacity_will_reject(
    field_name: str,
    value: str,
) -> None:
    with pytest.raises(ValidationError):
        WorkoutAggregationParams.model_validate(_BASE | {field_name: [value]})
