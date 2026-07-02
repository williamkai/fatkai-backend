"""fitness schema 驗證。"""

import pytest
from pydantic import ValidationError

from app.features.fitness.schemas.exercise_schema import ExerciseUpdate


@pytest.mark.unit
def test_exercise_update_given_omitted_name_will_accept() -> None:
    parsed = ExerciseUpdate.model_validate({"part": "胸"})
    assert "name" not in parsed.model_fields_set


@pytest.mark.parametrize("name", ["", "   "])
@pytest.mark.unit
def test_exercise_update_given_empty_name_will_raise_validation_error(name: str) -> None:
    with pytest.raises(ValidationError):
        ExerciseUpdate.model_validate({"name": name})
