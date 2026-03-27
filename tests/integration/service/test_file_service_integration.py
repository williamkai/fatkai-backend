from __future__ import annotations

from contextlib import suppress
from pathlib import Path

import pytest

from app.core.config import settings
from app.core.exceptions.types import NotFoundError
from app.database.postgres import AsyncSessionLocal
from app.repositories.file_resource_repo import FileResourceRepository
from app.services.file_service import FileService


@pytest.mark.asyncio
async def test_get_local_file_path_returns_existing_file() -> None:
    upload_dir: Path = settings.UPLOAD_DIR
    upload_dir.mkdir(parents=True, exist_ok=True)

    try:
        filename = "test-local-file.png"
        target_path = upload_dir / filename
        target_path.write_bytes(b"not-a-real-image")

        async with AsyncSessionLocal() as session:
            file_service = FileService(file_repo=FileResourceRepository(session))
            local_path = file_service.get_local_file_path(filename)

        assert local_path == target_path
        assert local_path.exists()
    finally:
        with suppress(Exception):
            (upload_dir / "test-local-file.png").unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_get_local_file_path_blocks_path_traversal() -> None:
    async with AsyncSessionLocal() as session:
        file_service = FileService(file_repo=FileResourceRepository(session))

        with pytest.raises(NotFoundError, match="找不到該圖片檔案"):
            file_service.get_local_file_path("../secret.png")

        with pytest.raises(NotFoundError, match="找不到該圖片檔案"):
            file_service.get_local_file_path("nested/secret.png")
