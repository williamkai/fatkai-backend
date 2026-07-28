"""fitness schema 驗證。"""

import pytest
from pydantic import ValidationError

from app.features.fitness.constants import EXERCISE_DESCRIPTION_MAX_LENGTH
from app.features.fitness.schemas.exercise_schema import ExerciseCreate, ExerciseUpdate


@pytest.mark.unit
def test_exercise_update_given_omitted_name_will_accept() -> None:
    parsed = ExerciseUpdate.model_validate({"part": "胸"})
    assert "name" not in parsed.model_fields_set


@pytest.mark.parametrize("name", ["", "   "])
@pytest.mark.unit
def test_exercise_update_given_empty_name_will_raise_validation_error(name: str) -> None:
    with pytest.raises(ValidationError):
        ExerciseUpdate.model_validate({"name": name})


@pytest.mark.unit
def test_exercise_description_given_max_length_will_accept_create_and_update() -> None:
    description = "動" * EXERCISE_DESCRIPTION_MAX_LENGTH

    created = ExerciseCreate.model_validate(
        {
            "name": "邊界測試動作",
            "description": description,
        }
    )
    updated = ExerciseUpdate.model_validate(
        {
            "description": description,
        }
    )

    assert created.description == description
    assert updated.description == description


@pytest.mark.unit
def test_exercise_create_given_description_over_max_length_will_raise_validation_error() -> None:
    description = "動" * (EXERCISE_DESCRIPTION_MAX_LENGTH + 1)

    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(
            {
                "name": "超限測試動作",
                "description": description,
            }
        )


@pytest.mark.unit
def test_exercise_update_given_description_over_max_length_will_raise_validation_error() -> None:
    description = "動" * (EXERCISE_DESCRIPTION_MAX_LENGTH + 1)

    with pytest.raises(ValidationError):
        ExerciseUpdate.model_validate(
            {
                "description": description,
            }
        )
