from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.shared.constants import ModuleCode

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_BASE = f"{settings.API_V1_STR}/notes"
_MODULE = ModuleCode.NOTE


def test_note_requires_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="note_no_module",
                email="note_no_module@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="note_no_module", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())


def test_note_crud_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="note_user",
                email="note_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="note_user", password="password123")
            hdrs = auth_headers(token)

            # Create
            resp = client.post(
                _BASE + "/",
                headers=hdrs,
                json={
                    "title": "測試筆記",
                    "content": "這是一篇測試筆記內容",
                    "tags": ["test"],
                    "visibility": "private",
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            note_id = body["data"]["id"]
            assert body["data"]["title"] == "測試筆記"
            assert body["data"]["visibility"] == "private"

            # List
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert len(body["data"]["items"]) >= 1

            # Get by ID
            resp = client.get(f"{_BASE}/{note_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["id"] == note_id

            # Update
            resp = client.patch(
                f"{_BASE}/{note_id}",
                headers=hdrs,
                json={"title": "更新筆記標題", "visibility": "public"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["title"] == "更新筆記標題"
            assert body["data"]["visibility"] == "public"

            # Delete
            resp = client.delete(f"{_BASE}/{note_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"] is True
    finally:
        asyncio.run(drop_schema())
