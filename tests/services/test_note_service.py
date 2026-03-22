# tests/services/test_note_service.py
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions.types import AccessDeniedError, NotFoundError
from app.models import Note, User, UserRole
from app.schemas.note_schema import NoteCreate, NoteUpdate
from app.services.note_service import NoteService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(*, id: int = 1, role_name: str = "user") -> User:
    role = UserRole(id=1, name=role_name, display_name="一般會員", is_default=True, permissions=[])
    user = User(
        id=id,
        user_uuid=str(uuid4()),
        email=f"user{id}@example.com",
        username=f"user{id}",
        password_hash="hashed",
        is_active=True,
        role_id=1,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    return user


def make_note(*, id: int = 1, user_id: int = 1, content: str = "測試內容") -> Note:
    note = Note(id=id, user_id=user_id, title="測試標題", content=content, tags=None)
    note.images = []
    return note


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_note_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_file_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(mock_note_repo: AsyncMock, mock_file_repo: AsyncMock) -> NoteService:
    return NoteService(note_repo=mock_note_repo, file_repo=mock_file_repo)


# ──────────────────────────────────────────────
#  _extract_image_urls  (純邏輯，直接呼叫)
# ──────────────────────────────────────────────


class TestExtractImageUrls:
    """NoteService._extract_image_urls — 從文字中解析本站圖片 URL"""

    def test_extracts_url_from_markdown_image_syntax(self, service: NoteService) -> None:
        """Markdown 圖片語法 `![](/v1/files/...)` 應能正確解析"""
        content = "![圖片](/v1/files/public/abc123.jpg) 一些文字"
        result = service._extract_image_urls(content)
        assert "/v1/files/public/abc123.jpg" in result

    def test_extracts_url_from_html_img_tag(self, service: NoteService) -> None:
        """HTML img 標籤 `<img src=\"/v1/files/...\">` 應能正確解析"""
        content = '<img src="/v1/files/public/xyz789.png">'
        result = service._extract_image_urls(content)
        assert "/v1/files/public/xyz789.png" in result

    def test_deduplicates_repeated_urls(self, service: NoteService) -> None:
        """相同 URL 出現多次時，結果應去重"""
        content = "![](/v1/files/public/dup.jpg) ![](/v1/files/public/dup.jpg)"
        result = service._extract_image_urls(content)
        assert result.count("/v1/files/public/dup.jpg") == 1

    def test_returns_empty_list_for_no_urls(self, service: NoteService) -> None:
        assert service._extract_image_urls("純文字，沒有圖片") == []

    def test_returns_empty_list_for_empty_content(self, service: NoteService) -> None:
        assert service._extract_image_urls("") == []

    def test_ignores_external_urls(self, service: NoteService) -> None:
        """外部網域的圖片不應被解析"""
        content = "![](https://external.com/image.jpg)"
        result = service._extract_image_urls(content)
        assert result == []


# ──────────────────────────────────────────────
#  get_note_by_id
# ──────────────────────────────────────────────


class TestGetNoteById:
    """NoteService.get_note_by_id — 查詢筆記（含權限）"""

    async def test_returns_note_to_owner(self, service: NoteService, mock_note_repo: AsyncMock) -> None:
        mock_note_repo.get_by_id.return_value = make_note(user_id=1)

        result = await service.get_note_by_id(1, make_user(id=1))

        assert result.id == 1

    async def test_admin_can_view_any_note(self, service: NoteService, mock_note_repo: AsyncMock) -> None:
        mock_note_repo.get_by_id.return_value = make_note(user_id=99)

        result = await service.get_note_by_id(1, make_user(id=1, role_name="admin"))

        assert result.id == 1

    async def test_raises_when_note_not_found(self, service: NoteService, mock_note_repo: AsyncMock) -> None:
        mock_note_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="找不到該筆記"):
            await service.get_note_by_id(999, make_user())

    async def test_raises_when_accessing_others_note(self, service: NoteService, mock_note_repo: AsyncMock) -> None:
        mock_note_repo.get_by_id.return_value = make_note(user_id=99)

        with pytest.raises(AccessDeniedError, match="無權查看此筆記"):
            await service.get_note_by_id(1, make_user(id=1))


# ──────────────────────────────────────────────
#  create_note
# ──────────────────────────────────────────────


class TestCreateNote:
    """NoteService.create_note — 建立筆記"""

    async def test_creates_note_and_binds_images_when_content_has_urls(
        self,
        service: NoteService,
        mock_note_repo: AsyncMock,
        mock_file_repo: AsyncMock,
    ) -> None:
        """內容含本站圖片 URL 時，應自動呼叫 bind_resources"""
        user = make_user(id=1)
        content = "說明 ![](/v1/files/public/img.jpg)"
        created_note = make_note(id=1, user_id=1, content=content)
        mock_note_repo.create.return_value = created_note
        mock_note_repo.get_by_id.return_value = created_note

        await service.create_note(user, NoteCreate(title="測試", content=content))

        mock_file_repo.bind_resources.assert_called_once()
        call_kwargs = mock_file_repo.bind_resources.call_args[1]
        assert call_kwargs["resource_type"] == "note"
        assert call_kwargs["resource_id"] == created_note.id

    async def test_creates_note_without_binding_when_no_images(
        self,
        service: NoteService,
        mock_note_repo: AsyncMock,
        mock_file_repo: AsyncMock,
    ) -> None:
        """內容無圖片時，不應呼叫 bind_resources"""
        user = make_user(id=1)
        note = make_note(user_id=1, content="純文字內容")
        mock_note_repo.create.return_value = note
        mock_note_repo.get_by_id.return_value = note

        await service.create_note(user, NoteCreate(title="測試", content="純文字內容"))

        mock_file_repo.bind_resources.assert_not_called()

    async def test_sets_user_id_on_create(
        self,
        service: NoteService,
        mock_note_repo: AsyncMock,
    ) -> None:
        """建立的筆記 data 應包含 user_id"""
        user = make_user(id=5)
        note = make_note(user_id=5)
        mock_note_repo.create.return_value = note
        mock_note_repo.get_by_id.return_value = note

        captured: dict = {}

        async def capture_create(data: dict) -> Note:
            captured.update(data)
            return note

        mock_note_repo.create.side_effect = capture_create

        await service.create_note(user, NoteCreate(title="測試", content="內容"))

        assert captured["user_id"] == 5


# ──────────────────────────────────────────────
#  update_note
# ──────────────────────────────────────────────


class TestUpdateNote:
    """NoteService.update_note — 更新筆記"""

    async def test_rebinds_images_when_content_updated(
        self,
        service: NoteService,
        mock_note_repo: AsyncMock,
        mock_file_repo: AsyncMock,
    ) -> None:
        """更新含圖片的內容時，應重新掃描並綁定圖片"""
        note = make_note(user_id=1)
        new_content = "新內容 ![](/v1/files/public/new.jpg)"
        updated_note = make_note(user_id=1, content=new_content)
        mock_note_repo.get_by_id.side_effect = [note, updated_note, updated_note]
        mock_note_repo.update.return_value = updated_note

        await service.update_note(1, make_user(id=1), NoteUpdate(content=new_content))

        mock_file_repo.bind_resources.assert_called_once()

    async def test_does_not_rebind_when_content_not_updated(
        self,
        service: NoteService,
        mock_note_repo: AsyncMock,
        mock_file_repo: AsyncMock,
    ) -> None:
        """只更新 title 時，不應觸發圖片重新綁定"""
        note = make_note(user_id=1)
        mock_note_repo.get_by_id.side_effect = [note, note, note]
        mock_note_repo.update.return_value = note

        await service.update_note(1, make_user(id=1), NoteUpdate(title="新標題"))

        mock_file_repo.bind_resources.assert_not_called()


# ──────────────────────────────────────────────
#  delete_note
# ──────────────────────────────────────────────


class TestDeleteNote:
    """NoteService.delete_note — 刪除筆記"""

    async def test_deletes_own_note_successfully(
        self,
        service: NoteService,
        mock_note_repo: AsyncMock,
    ) -> None:
        mock_note_repo.get_by_id.return_value = make_note(user_id=1)
        mock_note_repo.delete.return_value = True

        result = await service.delete_note(1, make_user(id=1))

        assert result is True
        mock_note_repo.delete.assert_called_once_with(1)

    async def test_raises_when_accessing_others_note(
        self,
        service: NoteService,
        mock_note_repo: AsyncMock,
    ) -> None:
        mock_note_repo.get_by_id.return_value = make_note(user_id=99)

        with pytest.raises(AccessDeniedError):
            await service.delete_note(1, make_user(id=1))
