# tests/services/test_note_service.py
"""NoteService 單元測試（Repository／附件同步以 mock、筆記以 SimpleNamespace 模擬）。"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.core.realtime import publish_force_disconnect
from app.features.file.services import FileService
from app.features.health import models as health_models  # noqa: F401
from app.features.note.repositories import NoteFileAttachmentRepository, NoteRepository, PrivateNoteListProjection
from app.features.note.schemas.note_schema import NoteCreate, NoteSearchParams, NoteUpdate
from app.features.note.services import NoteService
from app.features.note.utils.content_preview import (
    build_content_preview,
    build_note_content_summary,
    extract_cover_image_url,
)
from app.features.user import models as user_models  # noqa: F401
from app.shared.constants import NoteVisibility, RoleName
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


def _private_note_list_row(
    *,
    id: int = 1,
    title: str = "標題",
    content_excerpt: str = "內文",
    tags: list[str] | None = None,
    visibility: str = NoteVisibility.PRIVATE.value,
) -> PrivateNoteListProjection:
    """建立私人Note列表projection測試資料。"""
    return PrivateNoteListProjection(
        id=id,
        title=title,
        tags=tags if tags is not None else [],
        visibility=visibility,
        content_excerpt=content_excerpt,
        created_at=_dt(),
        updated_at=_dt(),
    )


def _token(user_id: int, *, admin: bool = False) -> TokenUser:
    role = RoleName.ADMIN if admin else RoleName.USER
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=role, active_modules=[])


def _svc(
    mock_db: AsyncMock,
    note_repo: AsyncMock,
    attachment_repo: AsyncMock | None = None,
    file_svc: AsyncMock | None = None,
) -> NoteService:
    return NoteService(
        mock_db,
        note_repo,
        attachment_repo or AsyncMock(spec=NoteFileAttachmentRepository),
        file_svc or AsyncMock(spec=FileService),
        AsyncMock(spec=Redis),
    )


@pytest.mark.unit
def test_build_content_preview_given_markdown_will_strip_syntax() -> None:
    """build_content_preview：移除 Markdown 語法並截斷摘要。"""
    content = "# 標題\n![img](https://x.com/a.png)\n[連結](https://x.com)\n**重點**文字"
    preview = build_content_preview(content)
    assert "img" not in preview
    assert "連結" not in preview
    assert "重點文字" in preview


@pytest.mark.unit
def test_build_content_preview_given_empty_will_return_empty() -> None:
    """build_content_preview：空內容回傳空字串。"""
    assert build_content_preview("") == ""


@pytest.mark.unit
@pytest.mark.parametrize(
    ("content", "expected"),
    (
        ("<p>Hello &amp; <strong>world</strong></p>", "Hello & world"),
        ("<p>可見</p><script>alert('x')</script><style>.x{}</style><p>文字</p>", "可見 文字"),
        ("<p>未閉合 <b>標籤", "未閉合 標籤"),
        ("**Markdown** <em>與 HTML</em>", "Markdown 與 HTML"),
    ),
)
def test_build_content_preview_given_html_will_return_visible_plain_text(content: str, expected: str) -> None:
    assert build_content_preview(content) == expected


@pytest.mark.unit
def test_extract_cover_image_url_given_markdown_image_will_return_first_url() -> None:
    """extract_cover_image_url：解析第一張 Markdown 圖片 URL。"""
    content = "前言 ![cover](https://cdn.example/cover.png) ![other](https://cdn.example/other.png)"
    assert extract_cover_image_url(content) == "https://cdn.example/cover.png"


@pytest.mark.unit
def test_extract_cover_image_url_given_no_image_will_return_none() -> None:
    """extract_cover_image_url：無圖片時回傳 None。"""
    assert extract_cover_image_url("純文字") is None


@pytest.mark.unit
def test_note_content_summary_given_many_unclosed_images_will_stay_bounded() -> None:
    """大量未閉合image marker必須單次線性掃描且摘要固定上限。"""
    summary = build_note_content_summary("![" * 100_000)

    assert len(summary.content_preview) == 80
    assert summary.cover_image_url is None


@pytest.mark.unit
def test_note_content_summary_given_oversized_first_image_url_will_omit_cover() -> None:
    """封面URL本身也有界；第一張過長時不可改取後續圖片。"""
    content = f"![first](https://example.com/{'a' * 3000}) ![second](https://example.com/ok.png)"

    summary = build_note_content_summary(content)

    assert summary.content_preview == ""
    assert summary.cover_image_url is None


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
async def test_sync_note_content_given_owned_files_will_sync_ids_by_content_order() -> None:
    """_sync_note_content：依 content URL 順序同步 owner 檔案。"""
    mock_db = AsyncMock(spec=AsyncSession)
    base = settings.API_V1_STR
    first_url = f"{base}/files/public/a.png"
    second_url = f"{base}/files/public/b.png"
    content = f"![]({second_url}) ![]({first_url}) ![]({second_url})"
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id = AsyncMock(return_value=[])
    file_svc = AsyncMock(spec=FileService)
    file_svc.get_owned_files_by_urls_for_update = AsyncMock(
        return_value=[
            SimpleNamespace(id=1, url=first_url),
            SimpleNamespace(id=2, url=second_url),
        ]
    )
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository), attachment_repo=attachment_repo, file_svc=file_svc)

    await svc._sync_note_content(note_id=10, owner_id=4, content=content)

    file_svc.get_owned_files_by_urls_for_update.assert_awaited_once_with(user_id=4, urls=[second_url, first_url])
    attachment_repo.delete_by_note_id_and_file_ids.assert_awaited_once_with(note_id=10, file_ids=set())
    new_items = attachment_repo.save_changes.await_args.args[0]
    assert [(item.file_resource_id, item.sort_order) for item in new_items] == [(2, 0), (1, 1)]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_sync_note_content_given_other_user_file_url_will_not_attach() -> None:
    """_sync_note_content：非 owner 檔案 URL 不會建立附件。"""
    mock_db = AsyncMock(spec=AsyncSession)
    base = settings.API_V1_STR
    img_url = f"{base}/files/public/other-user.webp"
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id = AsyncMock(return_value=[])
    file_svc = AsyncMock(spec=FileService)
    file_svc.get_owned_files_by_urls_for_update = AsyncMock(return_value=[])
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository), attachment_repo=attachment_repo, file_svc=file_svc)

    await svc._sync_note_content(note_id=15, owner_id=4, content=f"![i]({img_url})")

    file_svc.get_owned_files_by_urls_for_update.assert_awaited_once_with(user_id=4, urls=[img_url])
    attachment_repo.delete_by_note_id_and_file_ids.assert_awaited_once_with(note_id=15, file_ids=set())
    attachment_repo.save_changes.assert_awaited_once_with([])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_sync_note_content_given_existing_attachments_will_delete_missing_and_reorder() -> None:
    """_sync_note_content：同步時會刪除缺少的附件並更新排序。"""
    mock_db = AsyncMock(spec=AsyncSession)
    base = settings.API_V1_STR
    first_url = f"{base}/files/public/a.png"
    second_url = f"{base}/files/public/b.png"
    existing_keep = SimpleNamespace(file_resource_id=1, sort_order=0)
    existing_remove = SimpleNamespace(file_resource_id=99, sort_order=1)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id = AsyncMock(return_value=[existing_keep, existing_remove])
    file_svc = AsyncMock(spec=FileService)
    file_svc.get_owned_files_by_urls_for_update = AsyncMock(
        return_value=[
            SimpleNamespace(id=1, url=first_url),
            SimpleNamespace(id=2, url=second_url),
        ]
    )
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository), attachment_repo=attachment_repo, file_svc=file_svc)

    await svc._sync_note_content(note_id=20, owner_id=7, content=f"![]({second_url}) ![]({first_url})")

    attachment_repo.delete_by_note_id_and_file_ids.assert_awaited_once_with(note_id=20, file_ids={99})
    assert existing_keep.sort_order == 1
    new_items = attachment_repo.save_changes.await_args.args[0]
    assert [(item.file_resource_id, item.sort_order) for item in new_items] == [(2, 0)]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_note_given_no_embedded_urls_will_sync_empty_attachments(mock_db: AsyncMock) -> None:
    """create_note：建立後同步附件，仍 commit。"""
    created = _note_row(id=10, content="純文字")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.create = AsyncMock(return_value=created)
    note_repo.get_by_id = AsyncMock(return_value=created)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id.return_value = []
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, attachment_repo=attachment_repo, file_svc=file_svc)

    body = NoteCreate(title="T", content="純文字", tags=[])
    result = await svc.create_note(_token(3), body)

    note_repo.create.assert_awaited_once()
    payload = note_repo.create.await_args[0][0]
    assert payload["user_id"] == 3
    file_svc.get_owned_files_by_urls_for_update.assert_not_called()
    attachment_repo.list_by_note_id.assert_awaited_once_with(10)
    attachment_repo.save_changes.assert_awaited_once_with([])
    mock_db.commit.assert_awaited_once()
    assert result.id == 10


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_note_given_urls_in_content_will_sync_owned_attachments(mock_db: AsyncMock) -> None:
    """create_note：內文含圖片 URL 時同步附件。"""
    base = settings.API_V1_STR
    img_url = f"{base}/files/public/x.webp"
    created = _note_row(id=11, content=f"![i]({img_url})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.create = AsyncMock(return_value=created)
    note_repo.get_by_id = AsyncMock(return_value=created)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id.return_value = []
    file_svc = AsyncMock(spec=FileService)
    file_svc.get_owned_files_by_urls_for_update.return_value = [SimpleNamespace(id=7, url=img_url)]
    svc = _svc(mock_db, note_repo, attachment_repo=attachment_repo, file_svc=file_svc)

    body = NoteCreate(title="圖", content=created.content, tags=["a"])
    await svc.create_note(_token(4), body)

    file_svc.get_owned_files_by_urls_for_update.assert_awaited_once_with(user_id=4, urls=[img_url])
    new_items = attachment_repo.save_changes.await_args.args[0]
    assert [(item.note_id, item.file_resource_id, item.sort_order) for item in new_items] == [(11, 7, 0)]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_note_given_precommit_refetch_none_will_not_commit(mock_db: AsyncMock) -> None:
    """create_note：回應graph不存在時不得永久提交。"""
    created = _note_row(id=12, content="純文字")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.create = AsyncMock(return_value=created)
    note_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await svc.create_note(_token(4), NoteCreate(title="圖", content="純文字", tags=[]))

    mock_db.commit.assert_not_awaited()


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
async def test_get_note_by_id_given_other_user_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """普通 Note API 不因 Admin 身分放寬私人資料 owner scope。"""
    note = _note_row(id=4, user_id=2)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(AccessDeniedError, match="無權查看"):
        await svc.get_note_by_id(4, _token(9, admin=True))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_notes_given_repo_page_will_map_to_page_data(mock_db: AsyncMock) -> None:
    """search_notes：將 Repository 分頁結果轉成 PageData[NoteListRead]。"""
    row = _private_note_list_row(id=20, title="搜尋結果", content_excerpt="# Hello **world**")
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
        visibility=None,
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
    note_repo.get_by_id_for_update = AsyncMock(return_value=None)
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
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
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
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"title": "y"})
    with pytest.raises(NotFoundError, match="更新失敗"):
        await svc.update_note(7, _token(1), obj_in)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_precommit_refetch_none_will_not_commit(mock_db: AsyncMock) -> None:
    """update_note：更新後回應graph不存在時不得永久提交。"""
    old = _note_row(id=17, user_id=1, title="舊標")
    updated = _note_row(id=17, user_id=1, title="新標")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=None)
    note_repo.update = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(NotFoundError, match="更新失敗"):
        await svc.update_note(17, _token(1), NoteUpdate.model_validate({"title": "新標"}))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_title_only_will_not_sync_attachments(mock_db: AsyncMock) -> None:
    """update_note：僅改標題時不重新同步附件。"""
    base = settings.API_V1_STR
    img = f"{base}/files/public/keep.png"
    old = _note_row(id=8, user_id=1, content=f"![]({img})")
    updated = _note_row(id=8, user_id=1, title="新標", content=f"![]({img})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=updated)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, attachment_repo=attachment_repo, file_svc=file_svc)

    obj_in = NoteUpdate.model_validate({"title": "新標"})
    await svc.update_note(8, _token(1), obj_in)

    file_svc.get_owned_files_by_urls_for_update.assert_not_called()
    attachment_repo.save_changes.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_non_admin_requests_public_will_become_pending(mock_db: AsyncMock) -> None:
    """update_note：非 Admin 申請 public 時先轉為 pending，不直接公開。"""
    old = _note_row(id=12, user_id=1, visibility=NoteVisibility.PRIVATE.value)
    updated = _note_row(id=12, user_id=1, visibility=NoteVisibility.PENDING.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=updated)
    note_repo.update = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"visibility": NoteVisibility.PUBLIC.value})
    result = await svc.update_note(12, _token(1), obj_in)

    note_repo.update.assert_awaited_once_with(12, {"visibility": NoteVisibility.PENDING.value})
    assert result.visibility == NoteVisibility.PENDING.value


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_admin_requests_public_will_persist_immediately(mock_db: AsyncMock) -> None:
    """update_note：Admin 申請 public 時略過審核，直接生效。"""
    old = _note_row(id=18, user_id=9, visibility=NoteVisibility.PRIVATE.value)
    updated = _note_row(id=18, user_id=9, visibility=NoteVisibility.PUBLIC.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=updated)
    note_repo.update = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"visibility": NoteVisibility.PUBLIC.value})
    result = await svc.update_note(18, _token(9, admin=True), obj_in)

    note_repo.update.assert_awaited_once_with(18, {"visibility": NoteVisibility.PUBLIC.value})
    assert result.visibility == NoteVisibility.PUBLIC.value


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_already_public_edit_will_not_retrigger_review(mock_db: AsyncMock) -> None:
    """update_note：已核准公開的筆記再次送出 public（例如僅改內容後照送）不會退回 pending。"""
    old = _note_row(id=19, user_id=1, visibility=NoteVisibility.PUBLIC.value)
    updated = _note_row(id=19, user_id=1, visibility=NoteVisibility.PUBLIC.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=updated)
    note_repo.update = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"visibility": NoteVisibility.PUBLIC.value})
    result = await svc.update_note(19, _token(1), obj_in)

    note_repo.update.assert_awaited_once_with(19, {"visibility": NoteVisibility.PUBLIC.value})
    assert result.visibility == NoteVisibility.PUBLIC.value


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_rejected_resubmit_will_become_pending_again(mock_db: AsyncMock) -> None:
    """update_note：曾被駁回的筆記重新申請 public 時會再次進入 pending。"""
    old = _note_row(id=20, user_id=1, visibility=NoteVisibility.REJECTED.value)
    updated = _note_row(id=20, user_id=1, visibility=NoteVisibility.PENDING.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=updated)
    note_repo.update = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    obj_in = NoteUpdate.model_validate({"visibility": NoteVisibility.PUBLIC.value})
    result = await svc.update_note(20, _token(1), obj_in)

    note_repo.update.assert_awaited_once_with(20, {"visibility": NoteVisibility.PENDING.value})
    assert result.visibility == NoteVisibility.PENDING.value


@pytest.mark.unit
@pytest.mark.parametrize(
    ("current", "requested", "is_admin", "expected"),
    (
        (NoteVisibility.PRIVATE.value, NoteVisibility.PRIVATE.value, False, NoteVisibility.PRIVATE.value),
        (NoteVisibility.PUBLIC.value, NoteVisibility.PRIVATE.value, False, NoteVisibility.PRIVATE.value),
        (NoteVisibility.PRIVATE.value, NoteVisibility.PUBLIC.value, False, NoteVisibility.PENDING.value),
        (NoteVisibility.REJECTED.value, NoteVisibility.PUBLIC.value, False, NoteVisibility.PENDING.value),
        (NoteVisibility.PUBLIC.value, NoteVisibility.PUBLIC.value, False, NoteVisibility.PUBLIC.value),
        (NoteVisibility.PRIVATE.value, NoteVisibility.PUBLIC.value, True, NoteVisibility.PUBLIC.value),
    ),
)
def test_resolve_note_visibility_given_various_states_will_map_correctly(
    current: str, requested: str, is_admin: bool, expected: str
) -> None:
    """_resolve_note_visibility：涵蓋首次申請、已核准編輯照送、駁回重送、Admin 直接生效等狀態轉移。"""
    mock_db = AsyncMock(spec=AsyncSession)
    svc = _svc(mock_db, AsyncMock(spec=NoteRepository))
    assert svc._resolve_note_visibility(current, requested, is_admin) == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_approve_note_given_pending_will_set_public(mock_db: AsyncMock) -> None:
    """approve_note：審核中筆記核准後轉為 public。"""
    note = _note_row(id=30, visibility=NoteVisibility.PENDING.value)
    updated = _note_row(id=30, visibility=NoteVisibility.PUBLIC.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.transition_visibility = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    result = await svc.approve_note(30)

    note_repo.transition_visibility.assert_awaited_once_with(
        30, expected=NoteVisibility.PENDING, target=NoteVisibility.PUBLIC
    )
    assert result.visibility == NoteVisibility.PUBLIC.value
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reject_note_given_pending_will_set_rejected(mock_db: AsyncMock) -> None:
    """reject_note：審核中筆記駁回後轉為 rejected。"""
    note = _note_row(id=31, visibility=NoteVisibility.PENDING.value)
    updated = _note_row(id=31, visibility=NoteVisibility.REJECTED.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.transition_visibility = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    result = await svc.reject_note(31)

    note_repo.transition_visibility.assert_awaited_once_with(
        31, expected=NoteVisibility.PENDING, target=NoteVisibility.REJECTED
    )
    assert result.visibility == NoteVisibility.REJECTED.value


@pytest.mark.unit
@pytest.mark.asyncio
async def test_approve_note_given_not_pending_will_raise_business_error(mock_db: AsyncMock) -> None:
    """approve_note：非 pending 狀態的筆記不可審核。"""
    note = _note_row(id=32, visibility=NoteVisibility.PUBLIC.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(BusinessError, match="非審核中"):
        await svc.approve_note(32)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_approve_note_given_state_changed_after_read_will_raise_business_error_without_commit(
    mock_db: AsyncMock,
) -> None:
    """approve_note：讀到 pending 後作者已撤回為 private，條件式轉移 0 筆時應拒絕且不 commit。"""
    note = _note_row(id=33, visibility=NoteVisibility.PENDING.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.transition_visibility = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(BusinessError, match="非審核中"):
        await svc.approve_note(33)
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reject_note_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """reject_note：筆記不存在時拋 NotFoundError。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await svc.reject_note(99)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_take_down_note_given_public_will_set_private(mock_db: AsyncMock) -> None:
    """take_down_note：Admin 對已公開筆記即時下架，改為 private。"""
    note = _note_row(id=40, visibility=NoteVisibility.PUBLIC.value)
    updated = _note_row(id=40, visibility=NoteVisibility.PRIVATE.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.transition_visibility = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    result = await svc.take_down_note(40)

    note_repo.transition_visibility.assert_awaited_once_with(
        40, expected=NoteVisibility.PUBLIC, target=NoteVisibility.PRIVATE
    )
    assert result.visibility == NoteVisibility.PRIVATE.value
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_take_down_note_given_not_public_will_raise_business_error(mock_db: AsyncMock) -> None:
    """take_down_note：只有目前為 public 的筆記可以被下架。"""
    note = _note_row(id=41, visibility=NoteVisibility.PENDING.value)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(BusinessError, match="非公開狀態"):
        await svc.take_down_note(41)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_take_down_note_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """take_down_note：筆記不存在時拋 NotFoundError。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await svc.take_down_note(99)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_content_removes_image_will_sync_empty_attachments(mock_db: AsyncMock) -> None:
    """update_note：內文移除圖片 URL 時同步附件，不刪檔。"""
    base = settings.API_V1_STR
    old_url = f"{base}/files/public/old.png"
    old = _note_row(id=9, user_id=1, content=f"x ![]({old_url})")
    updated = _note_row(id=9, user_id=1, content="無圖")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=updated)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id.return_value = [SimpleNamespace(file_resource_id=3, sort_order=0)]
    svc = _svc(mock_db, note_repo, attachment_repo=attachment_repo)

    obj_in = NoteUpdate.model_validate({"content": "無圖"})
    await svc.update_note(9, _token(1), obj_in)

    attachment_repo.delete_by_note_id_and_file_ids.assert_awaited_once_with(note_id=9, file_ids={3})
    attachment_repo.save_changes.assert_awaited_once_with([])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_content_adds_image_will_sync_owned_attachments(mock_db: AsyncMock) -> None:
    """update_note：內文新增圖片 URL 時同步附件。"""
    base = settings.API_V1_STR
    new_url = f"{base}/files/public/new.jpg"
    old = _note_row(id=10, user_id=1, content="純文字")
    updated = _note_row(id=10, user_id=1, content=f"![]({new_url})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=updated)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id.return_value = []
    file_svc = AsyncMock(spec=FileService)
    file_svc.get_owned_files_by_urls_for_update.return_value = [SimpleNamespace(id=5, url=new_url)]
    svc = _svc(mock_db, note_repo, attachment_repo=attachment_repo, file_svc=file_svc)

    obj_in = NoteUpdate.model_validate({"content": updated.content})
    await svc.update_note(10, _token(1), obj_in)

    file_svc.get_owned_files_by_urls_for_update.assert_awaited_once_with(user_id=1, urls=[new_url])
    new_items = attachment_repo.save_changes.await_args.args[0]
    assert [(item.note_id, item.file_resource_id, item.sort_order) for item in new_items] == [(10, 5, 0)]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_note_given_other_user_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """普通 Note API 不允許 Admin 修改他人筆記或同步附件。"""
    base = settings.API_V1_STR
    new_url = f"{base}/files/public/owner.jpg"
    old = _note_row(id=16, user_id=2, content="純文字")
    updated = _note_row(id=16, user_id=2, content=f"![]({new_url})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=old)
    note_repo.update = AsyncMock(return_value=updated)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, attachment_repo=attachment_repo, file_svc=file_svc)

    obj_in = NoteUpdate.model_validate({"content": updated.content})
    with pytest.raises(AccessDeniedError, match="無權修改"):
        await svc.update_note(16, _token(99, admin=True), obj_in)

    note_repo.update.assert_not_called()
    file_svc.get_owned_files_by_urls_for_update.assert_not_called()
    attachment_repo.save_changes.assert_not_called()
    mock_db.commit.assert_not_called()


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
async def test_delete_note_given_other_user_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """普通 Note API 不允許 Admin 刪除他人筆記。"""
    note = _note_row(id=15, user_id=2)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_note(15, _token(9, admin=True))

    note_repo.soft_delete.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_note_given_images_will_clear_file_attachments_without_deleting_files(
    mock_db: AsyncMock,
) -> None:
    """delete_note 只做軟刪除，從未觸發 DB cascade（Note 沒有 hard delete 路徑），
    所以必須自己解除附件引用（讓孤兒清除／Admin 手動刪除能重新抓到這些檔案），
    但不觸碰 FileResource 本身——只解除綁定，不刪檔案。"""
    base = settings.API_V1_STR
    u = f"{base}/files/public/d.png"
    note = _note_row(id=13, user_id=1, content=f"![]({u})")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.soft_delete = AsyncMock(return_value=True)
    existing_attachment = SimpleNamespace(file_resource_id=99, sort_order=0)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id = AsyncMock(return_value=[existing_attachment])
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, attachment_repo=attachment_repo, file_svc=file_svc)

    ok = await svc.delete_note(13, _token(1))

    assert ok is True
    attachment_repo.delete_by_note_id_and_file_ids.assert_awaited_once_with(note_id=13, file_ids={99})
    note_repo.soft_delete.assert_awaited_once_with(13)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_note_given_no_urls_will_delete_and_release_attachment_refs(mock_db: AsyncMock) -> None:
    """delete_note：內文無圖片 URL 時也不需要同步附件。"""
    note = _note_row(id=14, user_id=1, content="無圖")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.soft_delete = AsyncMock(return_value=True)
    attachment_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    attachment_repo.list_by_note_id.return_value = []
    file_svc = AsyncMock(spec=FileService)
    svc = _svc(mock_db, note_repo, attachment_repo=attachment_repo, file_svc=file_svc)

    await svc.delete_note(14, _token(1))

    # 刪除時不解析內文 URL，只以空集合解除既有引用
    file_svc.get_owned_files_by_urls_for_update.assert_not_called()
    attachment_repo.save_changes.assert_awaited_once_with([])
    note_repo.soft_delete.assert_awaited_once_with(14)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_note_given_repo_returns_false_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_note：刪除目標在競態中消失時不得 commit。"""
    note = _note_row(id=17, user_id=1, content="無圖")
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=note)
    note_repo.soft_delete = AsyncMock(return_value=False)
    svc = _svc(mock_db, note_repo)

    with pytest.raises(NotFoundError, match="找不到該筆記"):
        await svc.delete_note(17, _token(1))

    mock_db.commit.assert_not_awaited()


def _capture_force_disconnect(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    publish = AsyncMock(spec=publish_force_disconnect)
    monkeypatch.setattr("app.features.note.services.note_service.publish_force_disconnect", publish)
    return publish


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("old_visibility", "new_visibility", "expect_disconnect"),
    [
        (NoteVisibility.PUBLIC.value, NoteVisibility.PRIVATE.value, True),
        (NoteVisibility.PUBLIC.value, NoteVisibility.PUBLIC.value, False),
        (NoteVisibility.PRIVATE.value, NoteVisibility.PRIVATE.value, False),
    ],
)
async def test_update_note_given_visibility_change_will_close_comment_room_only_when_leaving_public(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    old_visibility: str,
    new_visibility: str,
    expect_disconnect: bool,
) -> None:
    """只有從 public 轉為非 public 時，才在 commit 後通知所有 worker 關閉匿名留言 room。"""
    publish = _capture_force_disconnect(monkeypatch)
    old = _note_row(id=70, visibility=old_visibility)
    updated = _note_row(id=70, visibility=new_visibility)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id_for_update = AsyncMock(return_value=old)
    note_repo.get_by_id = AsyncMock(return_value=updated)
    note_repo.update = AsyncMock(return_value=updated)
    svc = _svc(mock_db, note_repo)

    await svc.update_note(70, _token(1), NoteUpdate.model_validate({"visibility": new_visibility}))

    assert [call.args[1] for call in publish.await_args_list] == (["note:70:comments"] if expect_disconnect else [])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_take_down_and_delete_public_note_given_public_note_will_close_comment_room(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Admin 下架與作者刪除公開筆記，都要關閉該筆記的匿名留言 room。"""
    publish = _capture_force_disconnect(monkeypatch)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=_note_row(id=71, visibility=NoteVisibility.PUBLIC.value))
    note_repo.transition_visibility = AsyncMock(return_value=_note_row(id=71, visibility=NoteVisibility.PRIVATE.value))
    note_repo.soft_delete = AsyncMock(return_value=True)
    svc = _svc(mock_db, note_repo)

    await svc.take_down_note(71)
    await svc.delete_note(71, _token(1))

    assert [call.args[1] for call in publish.await_args_list] == ["note:71:comments", "note:71:comments"]
