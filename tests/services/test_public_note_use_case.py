# tests/services/test_public_note_use_case.py
"""PublicNoteUseCase 單元測試（Note + User nickname 聚合）。"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.features.note.repositories import NoteRepository
from app.features.user.repositories import UserRepository
from app.shared.constants import ModuleCode, NoteVisibility
from app.shared.types import PaginationResult
from app.use_cases.note import PublicNoteUseCase
from app.use_cases.note.constants import GUIDE_NOTES_MAX, GuideTopic
from app.use_cases.note.schemas import NoteGuideParams, NotePublicSearchParams


def _dt() -> datetime:
    return datetime(2026, 1, 15, 12, 0, 0)


def _note_row(
    *,
    id: int = 1,
    user_id: int = 1,
    title: str = "標題",
    content: str = "內文",
    tags: list[str] | None = None,
    visibility: str = NoteVisibility.PUBLIC.value,
    images: list | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=id,
        user_id=user_id,
        title=title,
        content=content,
        content_excerpt=content,
        tags=tags if tags is not None else [],
        visibility=visibility,
        created_at=_dt(),
        updated_at=_dt(),
        images=images if images is not None else [],
    )


def _use_case(*, note_repo: AsyncMock, user_repo: AsyncMock | None = None) -> PublicNoteUseCase:
    return PublicNoteUseCase(
        note_repo=note_repo,
        user_repo=user_repo or AsyncMock(spec=UserRepository),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_user_nickname_will_include_author() -> None:
    """get_public_note_by_id：批次暱稱投影有值時帶 author_nickname。"""
    row = _note_row(id=32, user_id=7)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=row)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.map_nicknames_by_user_ids = AsyncMock(return_value={7: "筆記作者"})
    uc = _use_case(note_repo=note_repo, user_repo=user_repo)

    result = await uc.get_public_note_by_id(32)

    user_repo.map_nicknames_by_user_ids.assert_awaited_once_with([7])
    assert result.author_nickname == "筆記作者"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_no_nickname_will_return_none() -> None:
    """get_public_note_by_id：無暱稱時 author_nickname 為 None（不暴露 username）。"""
    row = _note_row(id=32, user_id=7)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=row)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.map_nicknames_by_user_ids = AsyncMock(return_value={7: None})
    uc = _use_case(note_repo=note_repo, user_repo=user_repo)

    result = await uc.get_public_note_by_id(32)

    assert result.author_nickname is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_public_notes_given_repo_page_will_map_to_page_data() -> None:
    """list_public_notes：分頁結果轉 PageData，並批次查暱稱一次。"""
    row = _note_row(id=30, user_id=5, content="公開摘要內容")
    page = PaginationResult(items=[row], total=1, page=1, per_page=20, total_pages=1)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.list_public_notes = AsyncMock(return_value=page)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.map_nicknames_by_user_ids = AsyncMock(return_value={5: "作者甲"})
    uc = _use_case(note_repo=note_repo, user_repo=user_repo)

    params = NotePublicSearchParams.model_validate({"keyword": "k", "page": 1, "per_page": 20})
    result = await uc.list_public_notes(params)

    note_repo.list_public_notes.assert_awaited_once_with(keyword="k", tag=None, page=1, per_page=20)
    user_repo.map_nicknames_by_user_ids.assert_awaited_once_with([5])
    assert result.items[0].id == 30
    assert result.items[0].content_preview == "公開摘要內容"
    assert result.items[0].author_nickname == "作者甲"
    assert result.total == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_not_public_will_raise_not_found() -> None:
    """get_public_note_by_id：非公開或不存在時拋 NotFoundError。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=None)
    uc = _use_case(note_repo=note_repo)

    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await uc.get_public_note_by_id(99)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_public_will_return_read() -> None:
    """get_public_note_by_id：公開筆記回傳 NotePublicRead。"""
    row = _note_row(id=31)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=row)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.map_nicknames_by_user_ids = AsyncMock(return_value={1: None})
    uc = _use_case(note_repo=note_repo, user_repo=user_repo)

    result = await uc.get_public_note_by_id(31)

    assert result.id == 31
    assert result.title == row.title


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_images_will_omit_filename() -> None:
    """get_public_note_by_id：公開筆記 images 不回傳原始檔名。"""
    image = SimpleNamespace(
        url=f"{settings.API_V1_STR}/files/public/abc123.jpg",
        filename="敏感檔名.jpg",
        file_type="image/jpeg",
    )
    row = _note_row(id=33, images=[image])
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=row)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.map_nicknames_by_user_ids = AsyncMock(return_value={1: None})
    uc = _use_case(note_repo=note_repo, user_repo=user_repo)

    result = await uc.get_public_note_by_id(33)

    assert len(result.images) == 1
    assert result.images[0].url == image.url
    assert result.images[0].file_type == "image/jpeg"
    dumped = result.images[0].model_dump()
    assert "filename" not in dumped


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_guide_notes_given_type_will_query_prefixed_tag_with_admin_authors() -> None:
    """list_guide_notes：以 guide:<type> 標籤與 admin 作者清單查詢，並帶上作者暱稱。"""
    row = _note_row(id=5, user_id=1, tags=["guide:DIET_LOG"])
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.list_public_by_tag_and_authors = AsyncMock(return_value=[row])
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.list_admin_user_ids = AsyncMock(return_value=[1])
    user_repo.map_nicknames_by_user_ids = AsyncMock(return_value={1: "站長"})
    uc = _use_case(note_repo=note_repo, user_repo=user_repo)

    result = await uc.list_guide_notes(NoteGuideParams(type=ModuleCode.DIET_LOG))

    note_repo.list_public_by_tag_and_authors.assert_awaited_once_with(
        tag="guide:DIET_LOG", author_ids=[1], limit=GUIDE_NOTES_MAX
    )
    assert [(item.id, item.author_nickname) for item in result] == [(5, "站長")]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_guide_notes_given_no_notes_will_return_empty_list() -> None:
    """list_guide_notes：查無文章時回傳空清單，不拋 NotFoundError。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.list_public_by_tag_and_authors = AsyncMock(return_value=[])
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.list_admin_user_ids = AsyncMock(return_value=[1])
    user_repo.map_nicknames_by_user_ids = AsyncMock(return_value={})
    uc = _use_case(note_repo=note_repo, user_repo=user_repo)

    result = await uc.list_guide_notes(NoteGuideParams(type=GuideTopic.WEIGHT_ENERGY_ANALYSIS))

    assert result == []


@pytest.mark.unit
def test_guide_topic_given_module_code_will_not_collide() -> None:
    """GuideTopic 與 ModuleCode 的值不得重疊，否則同一個 tag 會同時代表模組說明與情境導覽。"""
    assert {topic.value for topic in GuideTopic}.isdisjoint({code.value for code in ModuleCode})
