import pytest
from pydantic import ValidationError

from app.features.coaching.schemas.training_schema import ProgramPatch, TemplateUpdate


@pytest.mark.unit
def test_template_update_given_only_expected_version_will_reject_empty_patch() -> None:
    with pytest.raises(ValidationError, match="至少要提供"):
        TemplateUpdate.model_validate({"expected_version": 1})


@pytest.mark.unit
@pytest.mark.parametrize("payload", [{"title": "新標題"}, {"note": None}, {"sets": []}])
def test_template_update_given_any_content_field_will_accept(payload: dict[str, object]) -> None:
    parsed = TemplateUpdate.model_validate({"expected_version": 1, **payload})

    assert parsed.expected_version == 1


@pytest.mark.unit
def test_program_patch_given_empty_days_will_reject_no_op_patch() -> None:
    with pytest.raises(ValidationError, match="至少要提供"):
        ProgramPatch.model_validate({"expected_version": 1, "days": []})


@pytest.mark.unit
def test_program_patch_given_rest_day_will_accept() -> None:
    parsed = ProgramPatch.model_validate({"expected_version": 1, "days": [{"weekday": 6, "content": {}}]})

    assert [day.weekday for day in parsed.days] == [6]
