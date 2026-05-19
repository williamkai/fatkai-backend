from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.shared.constants import ModuleCode, NoteVisibility

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_PRIVATE_BASE = f"{settings.API_V1_STR}/notes"
_PUBLIC_BASE = f"{settings.API_V1_STR}/notes/public"
_MODULE = ModuleCode.NOTE


def test_public_note_list_and_get_without_auth() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="public_note_author",
                email="public_note_author@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="public_note_author", password="password123")
            hdrs = auth_headers(token)

            create_resp = client.post(
                _PRIVATE_BASE + "/",
                headers=hdrs,
                json={
                    "title": "公開測試文",
                    "content": "給訪客看的內容",
                    "tags": ["public"],
                    "visibility": NoteVisibility.PUBLIC.value,
                },
            )
            assert create_resp.status_code == 200
            public_id = create_resp.json()["data"]["id"]

            private_resp = client.post(
                _PRIVATE_BASE + "/",
                headers=hdrs,
                json={
                    "title": "私人測試文",
                    "content": "不應被訪客讀到",
                    "tags": [],
                    "visibility": NoteVisibility.PRIVATE.value,
                },
            )
            assert private_resp.status_code == 200
            private_id = private_resp.json()["data"]["id"]

            list_resp = client.get(_PUBLIC_BASE + "/")
            assert list_resp.status_code == 200
            list_body = list_resp.json()
            assert list_body["result"] is True
            public_ids = [item["id"] for item in list_body["data"]["items"]]
            assert public_id in public_ids
            assert private_id not in public_ids

            get_resp = client.get(f"{_PUBLIC_BASE}/{public_id}")
            assert get_resp.status_code == 200
            assert get_resp.json()["data"]["title"] == "公開測試文"

            private_get_resp = client.get(f"{_PUBLIC_BASE}/{private_id}")
            assert private_get_resp.status_code == 404
    finally:
        asyncio.run(drop_schema())
