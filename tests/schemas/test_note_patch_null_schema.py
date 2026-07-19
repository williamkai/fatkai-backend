import pytest
from pydantic import ValidationError

from app.features.note.schemas.note_schema import NoteUpdate


@pytest.mark.unit
@pytest.mark.parametrize("field_name", ["title", "content", "visibility"])
def test_note_patch_schema_given_required_field_is_explicit_null_will_reject(field_name: str) -> None:
    with pytest.raises(ValidationError):
        NoteUpdate.model_validate({field_name: None})


@pytest.mark.unit
def test_note_patch_schema_given_tags_is_null_will_preserve_clear() -> None:
    parsed = NoteUpdate.model_validate({"tags": None})

    assert "tags" in parsed.model_fields_set
    assert parsed.tags is None


@pytest.mark.unit
def test_note_patch_schema_given_required_fields_are_omitted_will_allow_partial_update() -> None:
    parsed = NoteUpdate.model_validate({})

    assert parsed.model_fields_set == set()
