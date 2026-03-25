# tests/services/test_file_service.py
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.exceptions.types import BusinessError, NotFoundError
from app.models import FileResource, User, UserRole
from app.services.file_service import FileService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(*, id: int = 1) -> User:
    role = UserRole(id=1, name="user", display_name="一般會員", is_default=True, permissions=[])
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


def make_upload_file(
    *,
    filename: str = "test.jpg",
    content_type: str = "image/jpeg",
    content: bytes = b"fake image content",
) -> MagicMock:
    """建立模擬的 FastAPI UploadFile 物件"""
    mock_file = MagicMock()
    mock_file.filename = filename
    mock_file.content_type = content_type
    mock_file.read = AsyncMock(return_value=content)
    return mock_file


def make_file_resource(*, id: int = 1, user_id: int = 1) -> FileResource:
    return FileResource(
        id=id,
        user_id=user_id,
        url="/v1/files/public/abc123.jpg",
        filename="test.jpg",
        file_type="image/jpeg",
        resource_type="note",
        resource_id=0,
    )


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(mock_repo: AsyncMock) -> FileService:
    return FileService(file_repo=mock_repo)


# ──────────────────────────────────────────────
#  upload_file
# ──────────────────────────────────────────────


class TestUploadFile:
    """FileService.upload_file — 檔案上傳流程"""

    async def test_raises_when_file_type_is_not_image(self, service: FileService, mock_repo: AsyncMock) -> None:
        """非圖片格式應拋出 BusinessError"""
        upload = make_upload_file(filename="doc.pdf", content_type="application/pdf")

        with pytest.raises(BusinessError, match="僅支援上傳圖片格式"):
            await service.upload_file(make_user(), upload, "note")

        mock_repo.create.assert_not_called()

    async def test_saves_file_and_creates_db_record(self, service: FileService, mock_repo: AsyncMock) -> None:
        """有效圖片應儲存到磁碟並寫入資料庫"""
        user = make_user(id=1)
        upload = make_upload_file(content_type="image/png", filename="photo.png")
        mock_repo.create.return_value = make_file_resource()

        mock_file_handle = AsyncMock()
        mock_file_handle.write = AsyncMock()
        mock_file_handle.__aenter__.return_value = mock_file_handle
        mock_file_handle.__aexit__.return_value = False

        with patch("app.services.file_service.anyio.open_file", new=AsyncMock(return_value=mock_file_handle)):
            result = await service.upload_file(user, upload, "note")

        mock_repo.create.assert_called_once()
        create_data = mock_repo.create.call_args[0][0]
        assert create_data["user_id"] == 1
        assert create_data["file_type"] == "image/png"
        assert create_data["resource_id"] == 0
        assert result.id == 1

    async def test_generates_unique_filename_to_prevent_overwrite(
        self, service: FileService, mock_repo: AsyncMock
    ) -> None:
        """每次上傳應產生不同的唯一檔名（UUID hex + 原始副檔名）"""
        upload = make_upload_file(filename="avatar.jpg", content_type="image/jpeg")
        mock_repo.create.return_value = make_file_resource()

        filenames: list[str] = []

        async def capture_create(data: dict) -> FileResource:
            filenames.append(data["url"])
            return make_file_resource()

        mock_repo.create.side_effect = capture_create

        mock_file_handle = AsyncMock()
        mock_file_handle.write = AsyncMock()
        mock_file_handle.__aenter__.return_value = mock_file_handle
        mock_file_handle.__aexit__.return_value = False

        await service.upload_file(make_user(), upload, "note")
        await service.upload_file(make_user(), upload, "note")

        with patch("app.services.file_service.anyio.open_file", new=AsyncMock(return_value=mock_file_handle)):
            await service.upload_file(make_user(), upload, "note")
            await service.upload_file(make_user(), upload, "note")

        assert filenames[0] != filenames[1]

    async def test_url_contains_api_prefix_and_filename(self, service: FileService, mock_repo: AsyncMock) -> None:
        """產生的 URL 應包含 API 前綴與原始副檔名"""
        upload = make_upload_file(filename="photo.jpg", content_type="image/jpeg")
        mock_repo.create.return_value = make_file_resource()

        captured: dict = {}

        async def capture_create(data: dict) -> FileResource:
            captured.update(data)
            return make_file_resource()

        mock_repo.create.side_effect = capture_create

        mock_file_handle = AsyncMock()
        mock_file_handle.write = AsyncMock()
        mock_file_handle.__aenter__.return_value = mock_file_handle
        mock_file_handle.__aexit__.return_value = False

        with patch("app.services.file_service.anyio.open_file", new=AsyncMock(return_value=mock_file_handle)):
            await service.upload_file(make_user(), upload, "note")

        assert "/v1/files/public/" in captured["url"]
        assert captured["url"].endswith(".jpg")

    async def test_accepts_all_allowed_image_types(self, service: FileService, mock_repo: AsyncMock) -> None:
        """應支援 jpeg, png, gif, webp 四種格式"""
        allowed_types = [
            ("image/jpeg", ".jpg"),
            ("image/png", ".png"),
            ("image/gif", ".gif"),
            ("image/webp", ".webp"),
        ]
        mock_repo.create.return_value = make_file_resource()

        for content_type, ext in allowed_types:
            upload = make_upload_file(filename=f"test{ext}", content_type=content_type)

            mock_file_handle = AsyncMock()
            mock_file_handle.write = AsyncMock()
            mock_file_handle.__aenter__.return_value = mock_file_handle
            mock_file_handle.__aexit__.return_value = False

            with patch("app.services.file_service.anyio.open_file", new=AsyncMock(return_value=mock_file_handle)):
                result = await service.upload_file(make_user(), upload, "note")

            assert result is not None


# ──────────────────────────────────────────────
#  get_local_file_path
# ──────────────────────────────────────────────


class TestGetLocalFilePath:
    """FileService.get_local_file_path — 取得本地檔案路徑"""

    def test_returns_path_when_file_exists(self, service: FileService) -> None:
        """檔案存在時應回傳正確的 Path 物件"""
        with patch.object(Path, "exists", return_value=True):
            result = service.get_local_file_path("abc123.jpg")

        assert result.name == "abc123.jpg"

    def test_raises_when_file_does_not_exist(self, service: FileService) -> None:
        """檔案不存在應拋出 NotFoundError"""
        with patch.object(Path, "exists", return_value=False), pytest.raises(NotFoundError, match="找不到該圖片檔案"):
            service.get_local_file_path("nonexistent.jpg")

    def test_raises_when_path_traversal_detected(self, service: FileService) -> None:
        """包含 '../' 或目錄分隔符的輸入應拒絕"""
        with pytest.raises(NotFoundError, match="找不到該圖片檔案"):
            service.get_local_file_path("../secret.jpg")
