from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.shared.constants import ModuleCode
from app.core.factory import create_app

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_BASE = f"{settings.API_V1_STR}/exercises"
_MODULE = ModuleCode.EXERCISE_LIB


def test_exercise_requires_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="ex_no_module",
                email="ex_no_module@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="ex_no_module", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())


def test_exercise_crud_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="ex_user",
                email="ex_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="ex_user", password="password123")
            hdrs = auth_headers(token)

            # Create
            resp = client.post(
                _BASE + "/",
                headers=hdrs,
                json={"name": "臥推", "part": "chest", "exercise_type": "strength", "description": "基本胸部訓練"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            exercise_id = body["data"]["id"]
            assert body["data"]["name"] == "臥推"

            # List
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert len(body["data"]["items"]) >= 1

            # Get by ID
            resp = client.get(f"{_BASE}/{exercise_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["id"] == exercise_id

            # Update
            resp = client.patch(f"{_BASE}/{exercise_id}", headers=hdrs, json={"description": "更新描述"})
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["description"] == "更新描述"

            # Delete
            resp = client.delete(f"{_BASE}/{exercise_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"] is True
    finally:
        asyncio.run(drop_schema())
