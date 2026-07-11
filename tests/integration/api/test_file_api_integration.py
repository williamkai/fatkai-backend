from __future__ import annotations

import asyncio
import io
import shutil

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.shared.constants import ModuleCode

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_UPLOAD_URL = f"{settings.API_V1_STR}/files/upload"
_MODULE_FILES = ModuleCode.FILES
_MODULE_NOTE = ModuleCode.NOTE

# 最小合法 PNG (1x1 透明像素)
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _cleanup_uploads() -> None:
    """刪除測試產生的上傳目錄，避免殘留檔案。"""
    upload_dir = settings.UPLOAD_DIR
    if upload_dir.exists() and upload_dir.name != "uploads":
        shutil.rmtree(upload_dir, ignore_errors=True)


def test_file_upload_requires_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="file_no_module",
                email="file_no_module@example.com",
                password="password123",
                module_code=_MODULE_FILES,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="file_no_module", password="password123")
            hdrs = auth_headers(token)
            resp = client.post(
                _UPLOAD_URL,
                headers=hdrs,
                files={"file": ("test.png", io.BytesIO(_MINIMAL_PNG), "image/png")},
                data={"resource_type": "note"},
            )
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())
        _cleanup_uploads()


def test_file_upload_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="file_user",
                email="file_user@example.com",
                password="password123",
                module_code=_MODULE_FILES,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="file_user", password="password123")
            hdrs = auth_headers(token)

            resp = client.post(
                _UPLOAD_URL,
                headers=hdrs,
                files={"file": ("test.png", io.BytesIO(_MINIMAL_PNG), "image/png")},
                data={"resource_type": "note"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert "id" in body["data"]
            assert "url" in body["data"]
    finally:
        asyncio.run(drop_schema())
        _cleanup_uploads()


def test_file_upload_note_with_only_note_module_will_403() -> None:
    """僅持有 NOTE 時，resource_type=note 仍須 FILES，應 403。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="note_only_user",
                email="note_only_user@example.com",
                password="password123",
                module_code=_MODULE_NOTE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="note_only_user", password="password123")
            hdrs = auth_headers(token)
            resp = client.post(
                _UPLOAD_URL,
                headers=hdrs,
                files={"file": ("test.png", io.BytesIO(_MINIMAL_PNG), "image/png")},
                data={"resource_type": "note"},
            )
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())
        _cleanup_uploads()
