import pytest
from pydantic import BaseModel, ValidationError

from app.features.note.schemas.note_schema import NoteCreate, NoteUpdate


def _content(url_count: int, *, duplicate: bool = False) -> str:
    names = ["same.png"] * url_count if duplicate else [f"image-{index}.png" for index in range(url_count)]
    return " ".join(f"/v1/files/public/{name}" for name in names)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "payload"),
    (
        (NoteCreate, {"title": "附件上限", "content": _content(100)}),
        (NoteUpdate, {"content": _content(100)}),
    ),
)
def test_note_content_given_one_hundred_unique_file_urls_will_accept(
    schema: type[BaseModel],
    payload: dict[str, object],
) -> None:
    result = schema.model_validate(payload)

    assert result.model_dump()["content"] == payload["content"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "payload"),
    (
        (NoteCreate, {"title": "附件超限", "content": _content(101)}),
        (NoteUpdate, {"content": _content(101)}),
    ),
)
def test_note_content_given_one_hundred_one_unique_file_urls_will_reject(
    schema: type[BaseModel],
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="本站檔案 URL 最多 100 個"):
        schema.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "payload"),
    (
        (NoteCreate, {"title": "重複附件", "content": _content(101, duplicate=True)}),
        (NoteUpdate, {"content": _content(101, duplicate=True)}),
    ),
)
def test_note_content_given_duplicate_file_urls_will_count_unique_only(
    schema: type[BaseModel],
    payload: dict[str, object],
) -> None:
    result = schema.model_validate(payload)

    assert result.model_dump()["content"] == payload["content"]
