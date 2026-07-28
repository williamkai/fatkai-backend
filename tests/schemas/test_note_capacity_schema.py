"""Note內容、標籤與搜尋參數容量契約測試。"""

import pytest
from pydantic import ValidationError

from app.features.note.constants import (
    NOTE_CONTENT_MAX_LENGTH,
    NOTE_TAG_MAX_ITEMS,
    NOTE_TAG_MAX_LENGTH,
)
from app.features.note.schemas.note_schema import (
    NoteCreate,
    NoteSearchParams,
    NoteUpdate,
)

# =====================================================================
# content
# =====================================================================
_NOTE_SEARCH_KEYWORD_MAX_LENGTH = 200


@pytest.mark.unit
def test_note_create_given_content_at_max_length_will_accept() -> None:
    content = "筆" * NOTE_CONTENT_MAX_LENGTH

    parsed = NoteCreate.model_validate(
        {
            "title": "建立內容邊界測試",
            "content": content,
        }
    )

    assert parsed.content == content
    assert len(parsed.content) == NOTE_CONTENT_MAX_LENGTH


@pytest.mark.unit
def test_note_update_given_content_at_max_length_will_accept() -> None:
    content = "筆" * NOTE_CONTENT_MAX_LENGTH

    parsed = NoteUpdate.model_validate(
        {
            "content": content,
        }
    )

    assert parsed.content is not None
    assert parsed.content == content
    assert len(parsed.content) == NOTE_CONTENT_MAX_LENGTH


@pytest.mark.unit
def test_note_create_given_content_over_max_length_will_raise_validation_error() -> None:
    content = "筆" * (NOTE_CONTENT_MAX_LENGTH + 1)

    with pytest.raises(ValidationError):
        NoteCreate.model_validate(
            {
                "title": "建立內容超限測試",
                "content": content,
            }
        )


@pytest.mark.unit
def test_note_update_given_content_over_max_length_will_raise_validation_error() -> None:
    content = "筆" * (NOTE_CONTENT_MAX_LENGTH + 1)

    with pytest.raises(ValidationError):
        NoteUpdate.model_validate(
            {
                "content": content,
            }
        )


# =====================================================================
# tags collection
# =====================================================================


def _max_length_tags() -> list[str]:
    """建立數量與單一字串長度都位於合法上限的唯一標籤。"""
    return [f"{index:02d}" + ("標" * (NOTE_TAG_MAX_LENGTH - 2)) for index in range(NOTE_TAG_MAX_ITEMS)]


@pytest.mark.unit
def test_note_create_given_tags_at_item_and_string_limits_will_accept() -> None:
    tags = _max_length_tags()

    parsed = NoteCreate.model_validate(
        {
            "title": "建立標籤邊界測試",
            "content": "內容",
            "tags": tags,
        }
    )

    assert parsed.tags == tags
    assert len(parsed.tags) == NOTE_TAG_MAX_ITEMS
    assert all(len(tag) == NOTE_TAG_MAX_LENGTH for tag in parsed.tags)


@pytest.mark.unit
def test_note_update_given_tags_at_item_and_string_limits_will_accept() -> None:
    tags = _max_length_tags()

    parsed = NoteUpdate.model_validate(
        {
            "tags": tags,
        }
    )

    assert parsed.tags == tags
    assert parsed.tags is not None
    assert len(parsed.tags) == NOTE_TAG_MAX_ITEMS
    assert all(len(tag) == NOTE_TAG_MAX_LENGTH for tag in parsed.tags)


@pytest.mark.unit
def test_note_create_given_too_many_tags_will_raise_validation_error() -> None:
    tags = [f"tag-{index}" for index in range(NOTE_TAG_MAX_ITEMS + 1)]

    with pytest.raises(ValidationError):
        NoteCreate.model_validate(
            {
                "title": "建立標籤數量超限",
                "content": "內容",
                "tags": tags,
            }
        )


@pytest.mark.unit
def test_note_update_given_too_many_tags_will_raise_validation_error() -> None:
    tags = [f"tag-{index}" for index in range(NOTE_TAG_MAX_ITEMS + 1)]

    with pytest.raises(ValidationError):
        NoteUpdate.model_validate(
            {
                "tags": tags,
            }
        )


# =====================================================================
# single tag
# =====================================================================


@pytest.mark.unit
def test_note_create_given_tag_over_max_length_will_raise_validation_error() -> None:
    tag = "標" * (NOTE_TAG_MAX_LENGTH + 1)

    with pytest.raises(ValidationError):
        NoteCreate.model_validate(
            {
                "title": "建立單一標籤超限",
                "content": "內容",
                "tags": [tag],
            }
        )


@pytest.mark.unit
def test_note_update_given_tag_over_max_length_will_raise_validation_error() -> None:
    tag = "標" * (NOTE_TAG_MAX_LENGTH + 1)

    with pytest.raises(ValidationError):
        NoteUpdate.model_validate(
            {
                "tags": [tag],
            }
        )


@pytest.mark.unit
def test_note_tags_given_surrounding_whitespace_will_strip() -> None:
    created = NoteCreate.model_validate(
        {
            "title": "建立標籤空白正規化",
            "content": "內容",
            "tags": ["  fastapi  ", " python "],
        }
    )
    updated = NoteUpdate.model_validate(
        {
            "tags": ["  postgresql  "],
        }
    )

    assert created.tags == ["fastapi", "python"]
    assert updated.tags == ["postgresql"]


@pytest.mark.unit
@pytest.mark.parametrize("tag", ["", "   "])
def test_note_create_given_blank_tag_will_raise_validation_error(tag: str) -> None:
    with pytest.raises(ValidationError):
        NoteCreate.model_validate(
            {
                "title": "建立空白標籤",
                "content": "內容",
                "tags": [tag],
            }
        )


@pytest.mark.unit
@pytest.mark.parametrize("tag", ["", "   "])
def test_note_update_given_blank_tag_will_raise_validation_error(tag: str) -> None:
    with pytest.raises(ValidationError):
        NoteUpdate.model_validate(
            {
                "tags": [tag],
            }
        )


# =====================================================================
# search parameters
# =====================================================================


@pytest.mark.unit
def test_note_search_tag_given_max_length_will_accept_and_strip() -> None:
    tag = "標" * NOTE_TAG_MAX_LENGTH

    parsed = NoteSearchParams.model_validate(
        {
            "tag": f"  {tag}  ",
        }
    )

    assert parsed.tag is not None
    assert parsed.tag == tag
    assert len(parsed.tag) == NOTE_TAG_MAX_LENGTH


@pytest.mark.unit
def test_note_search_tag_given_over_max_length_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        NoteSearchParams.model_validate(
            {
                "tag": "標" * (NOTE_TAG_MAX_LENGTH + 1),
            }
        )


@pytest.mark.unit
@pytest.mark.parametrize("tag", ["", "   "])
def test_note_search_given_blank_tag_will_raise_validation_error(tag: str) -> None:
    with pytest.raises(ValidationError):
        NoteSearchParams.model_validate(
            {
                "tag": tag,
            }
        )


@pytest.mark.unit
def test_note_search_keyword_given_max_length_will_accept() -> None:
    keyword = "搜" * _NOTE_SEARCH_KEYWORD_MAX_LENGTH

    parsed = NoteSearchParams.model_validate(
        {
            "keyword": keyword,
        }
    )

    assert parsed.keyword is not None
    assert parsed.keyword == keyword
    assert len(parsed.keyword) == _NOTE_SEARCH_KEYWORD_MAX_LENGTH


@pytest.mark.unit
def test_note_search_keyword_given_over_max_length_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        NoteSearchParams.model_validate(
            {
                "keyword": "搜" * (_NOTE_SEARCH_KEYWORD_MAX_LENGTH + 1),
            }
        )
