# tests/services/test_note_service.py
"""NoteService 單元測試（Repository／檔案綁定以 mock、筆記以 SimpleNamespace 模擬）。"""

from datetime import datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.features.file.services import FileService
from app.features.note.models import Note
from app.features.note.repositories import NoteRepository
from app.features.note.schemas.note_schema import NoteCreate, NotePublicSearchParams, NoteSearchParams, NoteUpdate
from app.features.note.services import NoteService
from app.shared.constants import NoteVisibility, ResourceType, RoleName
from app.shared.security import TokenUser
from app.shared.types import PaginationResult


def _dt() -> datetime:
    """固定時間，供 NoteRead.model_validate。"""
    return datetime(2026, 1, 15, 12, 0, 0)


def _note_row(
    *,
    id: int = 1,
    user_id: int = 1,
    title: str = "標題",
    content: str = "內文",
    tags: list[str] | None = None,
    visibility: str = NoteVisibility.PRIVATE.value,
    images: list | None = None,
) -> SimpleNamespace:
    """建立可供 NoteRead.model_validate 使用的假筆記物件。"""
    return SimpleNamespace(
        id=id,
        user_id=user_id,
        title=title,
        content=content,
        tags=tags if tags is not None else [],
        visibility=visibility,
        created_at=_dt(),
        updated_at=_dt(),
        images=images if images is not None else [],
    )


def _token(user_id: int, *, admin: bool = False) -> TokenUser:
    role = RoleName.ADMIN if admin else RoleName.USER
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=role, active_modules=[])


def _svc(
    mock_db: AsyncMock,
    note_repo: AsyncMock,
    file_svc: AsyncMock | None = None,
) -> NoteService:
    return NoteService(
        mock_db,
        note_repo,
        file_svc or AsyncMock(spec=FileService),
    )


@pytest.mark.unit
def test_build_content_preview_given_markdown_will_strip_syntax() -> None:
    """_build_content_preview：移除 Markdown 語法並截斷摘要。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository))
    content = "# 標題\n![img](https://x.com/a.png)\n[連結](https://x.com)\n**重點**文字"
    preview = svc._build_content_preview(content)
    assert "img" not in preview
    assert "連結" not in preview
    assert "重點文字" in preview


@pytest.mark.unit
def test_build_content_preview_given_empty_will_return_empty() -> None:
    """_build_content_preview：空內容回傳空字串。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository))
    assert svc._build_content_preview("") == ""


@pytest.mark.unit
def test_extract_cover_image_url_given_markdown_image_will_return_first_url() -> None:
    """_extract_cover_image_url：解析第一張 Markdown 圖片 URL。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository))
    content = "前言 ![cover](https://cdn.example/cover.png) ![other](https://cdn.example/other.png)"
    assert svc._extract_cover_image_url(content) == "https://cdn.example/cover.png"


@pytest.mark.unit
def test_extract_cover_image_url_given_no_image_will_return_none() -> None:
    """_extract_cover_image_url：無圖片時回傳 None。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository))
    assert svc._extract_cover_image_url("純文字") is None


@pytest.mark.unit
def test_extract_image_urls_given_empty_will_return_empty() -> None:
    """_extract_image_urls：空字串或僅空白時回傳空列表。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository))
    assert svc._extract_image_urls("") == []
    assert svc._extract_image_urls("   ") == []


@pytest.mark.unit
def test_extract_image_urls_given_content_with_api_path_will_collect_unique_urls() -> None:
    """_extract_image_urls：從內文解析本站圖片 URL 並去重。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository))
    base = settings.API_V1_STR
    content = f"見圖 {base}/files/public/abc.png 與 {base}/files/public/abc.png"
    urls = svc._extract_image_urls(content)
    assert len(urls) == 1
    assert f"{base}/files/public/abc.png" in urls[0]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_note_given_no_embedded_urls_will_not_bind_files(mock_db: AsyncMock) -> None:
    """create_note：內文無圖片 URL 時不呼叫 bind_resources，仍 commit。"""
    mock_db.commit = AsyncMock()
    created = _note_row(id=10, content="純文字")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.create = AsyncMock(return_value=created)
    note_repo.get_by_id = AsyncMock(return_value=created)
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, file_svc)

    body = NoteCreate(title="T", content="純文字", tags=[])
    result = await svc.create_note(3, body)

    note_repo.create.assert_awaited_once()
    payload = note_repo.create.await_args[0][0]
    assert payload["user_id"] == 3
    file_svc.bind_resources.assert_not_called()
    mock_db.commit.assert_awaited_once()
    assert result.id == 10


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_note_given_urls_in_content_will_bind_resources(mock_db: AsyncMock) -> None:
    """create_note：內文含圖片 URL 時以 bind_resources 綁定 NOTE 資源。"""
    mock_db.commit = AsyncMock()
    base = settings.API_V1_STR
    img_url = f"{base}/files/public/x.webp"
    created = _note_row(id=11, content=f"![i]({img_url})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.create = AsyncMock(return_value=created)
    note_repo.get_by_id = AsyncMock(return_value=created)
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, file_svc)

    body = NoteCreate(title="圖", content=created.content, tags=["a"])
    await svc.create_note(4, body)

    file_svc.bind_resources.assert_awaited_once_with(
        user_id=4,
        urls=[img_url],
        resource_type=ResourceType.NOTE.value,
        resource_id=11,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_note_by_id_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """get_note_by_id：筆記不存在時拋 NotFoundError。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await svc.get_note_by_id(9, _token(1))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_note_by_id_given_other_user_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """get_note_by_id：非擁有者且非 admin 時拋 AccessDeniedError。"""
    note = _note_row(id=1, user_id=2)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(AccessDeniedError, match="無權查看"):
        await svc.get_note_by_id(1, _token(1))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_note_by_id_given_owner_will_return_read(mock_db: AsyncMock) -> None:
    """get_note_by_id：擁有者可讀取筆記。"""
    note = _note_row(id=3, user_id=5, title="我的")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    svc = _svc(mock_db, note_repo)

    result = await svc.get_note_by_id(3, _token(5))
    assert result.title == "我的"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_note_by_id_given_admin_will_return_read(mock_db: AsyncMock) -> None:
    """get_note_by_id：admin 可讀取他人筆記。"""
    note = _note_row(id=4, user_id=2)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    svc = _svc(mock_db, note_repo)

    result = await svc.get_note_by_id(4, _token(9, admin=True))
    assert result.id == 4


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_notes_given_repo_page_will_map_to_page_data(mock_db: AsyncMock) -> None:
    """search_notes：將 Repository 分頁結果轉成 PageData[NoteListRead]。"""
    row = _note_row(id=20, title="搜尋結果", content="# Hello **world**")
    page = PaginationResult(items=[row], total=1, page=1, per_page=20, total_pages=1)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.search_notes = AsyncMock(return_value=page)
    svc = _svc(mock_db, note_repo)

    params = NoteSearchParams.model_validate({"keyword": "k", "tag": "python", "page": 1, "per_page": 20})
    result = await svc.search_notes(7, params)

    note_repo.search_notes.assert_awaited_once_with(
        user_id=7,
        keyword="k",
        tag="python",
        page=1,
        per_page=20,
    )
    assert result.items[0].id == 20
    assert result.items[0].content_preview == "Hello world"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_note：筆記不存在時拋 NotFoundError。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"title": "x"})
    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await svc.update_note(1, _token(1), obj_in)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_forbidden_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """update_note：非擁有者且非 admin 時拋 AccessDeniedError。"""
    old = _note_row(id=6, user_id=2)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=old)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"title": "改"})
    with pytest.raises(AccessDeniedError, match="無權修改"):
        await svc.update_note(6, _token(1), obj_in)


@pytest.mark.asyncio
async def test_update_note_given_repo_returns_none_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_note：update 回傳 None 時拋 NotFoundError（更新失敗）。"""
    old = _note_row(id=7, user_id=1)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"title": "y"})
    with pytest.raises(NotFoundError, match="更新失敗"):
        await svc.update_note(7, _token(1), obj_in)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_title_only_will_not_touch_file_bindings(mock_db: AsyncMock) -> None:
    """update_note：僅改標題時不呼叫 bind／unbind。"""
    mock_db.commit = AsyncMock()
    base = settings.API_V1_STR
    img = f"{base}/files/public/keep.png"
    old = _note_row(id=8, user_id=1, content=f"![]({img})")
    updated = _note_row(id=8, user_id=1, title="新標", content=f"![]({img})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=updated)
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, file_svc)

    obj_in = NoteUpdate.model_validate({"title": "新標"})
    await svc.update_note(8, _token(1), obj_in)

    file_svc.bind_resources.assert_not_called()
    file_svc.purge_files_by_urls.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_visibility_public_will_persist(mock_db: AsyncMock) -> None:
    """update_note：可將 visibility 更新為 public。"""
    mock_db.commit = AsyncMock()
    old = _note_row(id=12, user_id=1, visibility=NoteVisibility.PRIVATE.value)
    updated = _note_row(id=12, user_id=1, visibility=NoteVisibility.PUBLIC.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(side_effect=[old, updated])
    note_repo.update = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"visibility": NoteVisibility.PUBLIC.value})
    result = await svc.update_note(12, _token(1), obj_in)

    note_repo.update.assert_awaited_once_with(12, {"visibility": NoteVisibility.PUBLIC.value})
    assert result.visibility == NoteVisibility.PUBLIC.value


@pytest.mark.unit
def test_validate_writable_visibility_given_profile_will_raise_business_error() -> None:
    """_validate_writable_visibility：profile 不可寫入。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository))
    with pytest.raises(BusinessError, match="visibility 僅支援"):
        svc._validate_writable_visibility(NoteVisibility.PROFILE.value)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_content_removes_image_will_unbind(mock_db: AsyncMock) -> None:
    """update_note：內文移除圖片 URL 時呼叫 unbind_resources。"""
    mock_db.commit = AsyncMock()
    base = settings.API_V1_STR
    old_url = f"{base}/files/public/old.png"
    old = _note_row(id=9, user_id=1, content=f"x ![]({old_url})")
    updated = _note_row(id=9, user_id=1, content="無圖")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=updated)
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, file_svc)

    obj_in = NoteUpdate.model_validate({"content": "無圖"})
    await svc.update_note(9, _token(1), obj_in)

    file_svc.purge_files_by_urls.assert_awaited_once_with([old_url])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_content_adds_image_will_bind(mock_db: AsyncMock) -> None:
    """update_note：內文新增圖片 URL 時呼叫 bind_resources。"""
    mock_db.commit = AsyncMock()
    base = settings.API_V1_STR
    new_url = f"{base}/files/public/new.jpg"
    old = _note_row(id=10, user_id=1, content="純文字")
    updated = _note_row(id=10, user_id=1, content=f"![]({new_url})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=updated)
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, file_svc)

    obj_in = NoteUpdate.model_validate({"content": updated.content})
    await svc.update_note(10, _token(1), obj_in)

    file_svc.bind_resources.assert_awaited_once_with(
        user_id=1,
        urls=[new_url],
        resource_type=ResourceType.NOTE.value,
        resource_id=10,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_note_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_note：筆記不存在時拋 NotFoundError。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await svc.delete_note(99, _token(1))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_note_given_forbidden_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """delete_note：非擁有者且非 admin 不可刪除。"""
    note = _note_row(id=12, user_id=2)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_note(12, _token(1))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_note_given_images_will_unbind_then_delete(mock_db: AsyncMock) -> None:
    """delete_note：先依內文 URL unbind，再 delete 筆記並 commit。"""
    mock_db.commit = AsyncMock()
    base = settings.API_V1_STR
    u = f"{base}/files/public/d.png"
    note = _note_row(id=13, user_id=1, content=f"![]({u})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.delete = AsyncMock()
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, file_svc)

    ok = await svc.delete_note(13, _token(1))

    assert ok is True
    file_svc.purge_files_by_urls.assert_awaited_once_with([u])
    note_repo.delete.assert_awaited_once_with(13)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_note_given_no_urls_will_delete_without_unbind(mock_db: AsyncMock) -> None:
    """delete_note：內文無圖片 URL 時不呼叫 unbind_resources。"""
    mock_db.commit = AsyncMock()
    note = _note_row(id=14, user_id=1, content="無圖")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.delete = AsyncMock()
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, file_svc)

    await svc.delete_note(14, _token(1))

    file_svc.purge_files_by_urls.assert_not_called()
    note_repo.delete.assert_awaited_once_with(14)


@pytest.mark.unit
def test_author_nickname_given_profile_nickname_will_return_nickname() -> None:
    """_author_nickname：有 profile 暱稱時回傳暱稱。"""
    note = _note_row()
    note.user = SimpleNamespace(nickname="公開作者", username="secret_login")
    assert NoteService._author_nickname(cast(Note, note)) == "公開作者"


@pytest.mark.unit
def test_author_nickname_given_no_nickname_will_return_none_not_username() -> None:
    """_author_nickname：未設定暱稱時回傳 None，不使用 username。"""
    note = _note_row()
    note.user = SimpleNamespace(nickname=None, username="secret_login")
    assert NoteService._author_nickname(cast(Note, note)) is None


@pytest.mark.unit
def test_author_nickname_given_no_user_will_return_none() -> None:
    """_author_nickname：無 user 關聯時回傳 None。"""
    note = _note_row()
    assert NoteService._author_nickname(cast(Note, note)) is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_user_nickname_will_include_author(
    mock_db: AsyncMock,
) -> None:
    """get_public_note_by_id：有暱稱時 NotePublicRead 帶 author_nickname。"""
    row = _note_row(id=32, visibility=NoteVisibility.PUBLIC.value)
    row.user = SimpleNamespace(nickname="筆記作者")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=row)
    svc = _svc(mock_db, note_repo)

    result = await svc.get_public_note_by_id(32)

    assert result.author_nickname == "筆記作者"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_public_notes_given_repo_page_will_map_to_page_data(mock_db: AsyncMock) -> None:
    """list_public_notes：將公開筆記分頁結果轉成 PageData[NotePublicListRead]。"""
    row = _note_row(id=30, visibility=NoteVisibility.PUBLIC.value, content="公開摘要內容")
    page = PaginationResult(items=[row], total=1, page=1, per_page=20, total_pages=1)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.list_public_notes = AsyncMock(return_value=page)
    svc = _svc(mock_db, note_repo)

    params = NotePublicSearchParams.model_validate({"keyword": "k", "page": 1, "per_page": 20})
    result = await svc.list_public_notes(params)

    note_repo.list_public_notes.assert_awaited_once_with(keyword="k", page=1, per_page=20)
    assert result.items[0].id == 30
    assert result.items[0].content_preview == "公開摘要內容"
    assert result.total == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_not_public_will_raise_not_found(mock_db: AsyncMock) -> None:
    """get_public_note_by_id：非公開或不存在時拋 NotFoundError。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await svc.get_public_note_by_id(99)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_public_will_return_read(mock_db: AsyncMock) -> None:
    """get_public_note_by_id：公開筆記回傳 NotePublicRead。"""
    row = _note_row(id=31, visibility=NoteVisibility.PUBLIC.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=row)
    svc = _svc(mock_db, note_repo)

    result = await svc.get_public_note_by_id(31)

    assert result.id == 31
    assert result.title == row.title


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_public_note_by_id_given_images_will_omit_filename(mock_db: AsyncMock) -> None:
    """get_public_note_by_id：公開筆記 images 不回傳原始檔名。"""
    image = SimpleNamespace(
        url=f"{settings.API_V1_STR}/files/public/abc123.jpg",
        filename="敏感檔名.jpg",
        file_type="image/jpeg",
    )
    row = _note_row(id=33, visibility=NoteVisibility.PUBLIC.value, images=[image])
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=row)
    svc = _svc(mock_db, note_repo)

    result = await svc.get_public_note_by_id(33)

    assert len(result.images) == 1
    assert result.images[0].url == image.url
    assert result.images[0].file_type == "image/jpeg"
    dumped = result.images[0].model_dump()
    assert "filename" not in dumped
