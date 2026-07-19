import pytest
from pydantic import BaseModel, ValidationError

from app.features.fitness.schemas.exercise_schema import ExerciseUpdate
from app.features.fitness.schemas.workout_schema import WorkoutSessionUpdate


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "field_name"),
    [(ExerciseUpdate, "name"), (WorkoutSessionUpdate, "start_time")],
)
def test_patch_schema_given_required_field_is_explicit_null_will_reject(
    schema: type[BaseModel],
    field_name: str,
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate({field_name: None})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "field_name"),
    [
        (ExerciseUpdate, "part"),
        (ExerciseUpdate, "exercise_type"),
        (ExerciseUpdate, "description"),
        (WorkoutSessionUpdate, "title"),
        (WorkoutSessionUpdate, "note"),
        (WorkoutSessionUpdate, "end_time"),
        (WorkoutSessionUpdate, "sets"),
    ],
)
def test_patch_schema_given_nullable_field_is_null_will_preserve_contract(
    schema: type[BaseModel],
    field_name: str,
) -> None:
    parsed = schema.model_validate({field_name: None})

    assert field_name in parsed.model_fields_set
    assert getattr(parsed, field_name) is None


@pytest.mark.unit
@pytest.mark.parametrize("schema", [ExerciseUpdate, WorkoutSessionUpdate])
def test_patch_schema_given_required_fields_are_omitted_will_allow_partial_update(
    schema: type[BaseModel],
) -> None:
    parsed = schema.model_validate({})

    assert parsed.model_fields_set == set()
