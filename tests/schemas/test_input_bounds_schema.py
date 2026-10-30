"""輸入邊界 schema 單元測試：BodyMetric 體重四捨五入、動作搜尋關鍵字長度、筆記標題下限。"""

import pytest
from pydantic import ValidationError

from app.features.fitness.schemas.exercise_schema import ExerciseSearchParams
from app.features.health.schemas.body_metric_schema import BodyMetricCreate, BodyMetricUpdate
from app.features.note.schemas.note_schema import NoteCreate, NoteUpdate


@pytest.mark.unit
@pytest.mark.parametrize("weight", ["0.004", "0.001", "0.0049"])
def test_body_metric_create_given_weight_rounding_to_zero_will_raise_validation_error(weight: str) -> None:
    with pytest.raises(ValidationError, match="weight"):
        BodyMetricCreate.model_validate({"weight": weight})


@pytest.mark.unit
@pytest.mark.parametrize("weight", ["0.004", "0.001"])
def test_body_metric_update_given_weight_rounding_to_zero_will_raise_validation_error(weight: str) -> None:
    with pytest.raises(ValidationError):
        BodyMetricUpdate.model_validate({"weight": weight})


@pytest.mark.unit
def test_body_metric_create_given_weight_rounding_to_min_unit_will_pass() -> None:
    assert str(BodyMetricCreate.model_validate({"weight": "0.005"}).weight) == "0.01"


@pytest.mark.unit
def test_exercise_search_params_given_overlong_keyword_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        ExerciseSearchParams.model_validate({"keyword": "a" * 101})


@pytest.mark.unit
def test_exercise_search_params_given_max_length_keyword_will_pass() -> None:
    assert ExerciseSearchParams.model_validate({"keyword": "a" * 100}).keyword == "a" * 100


@pytest.mark.unit
@pytest.mark.parametrize("title", ["", "   "])
def test_note_create_given_blank_title_will_raise_validation_error(title: str) -> None:
    with pytest.raises(ValidationError):
        NoteCreate.model_validate({"title": title, "content": "內容"})


@pytest.mark.unit
def test_note_update_given_blank_title_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        NoteUpdate.model_validate({"title": ""})
