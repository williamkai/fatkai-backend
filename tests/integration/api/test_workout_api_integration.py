from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.shared.constants import ModuleCode

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_BASE = f"{settings.API_V1_STR}/workout-logs"
_MODULE = ModuleCode.WORKOUT_LOG

_START_TIME = datetime(2024, 1, 15, 9, 0, 0, tzinfo=UTC).isoformat()
_END_TIME = datetime(2024, 1, 15, 10, 0, 0, tzinfo=UTC).isoformat()


def test_workout_requires_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="wk_no_module",
                email="wk_no_module@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="wk_no_module", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())


def test_workout_crud_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="wk_user",
                email="wk_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="wk_user", password="password123")
            hdrs = auth_headers(token)

            # Create session
            resp = client.post(
                _BASE + "/",
                headers=hdrs,
                json={"title": "早晨訓練", "start_time": _START_TIME, "end_time": _END_TIME, "note": "狀態很好"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            session_id = body["data"]["id"]
            assert body["data"]["title"] == "早晨訓練"

            # List sessions
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert len(body["data"]["items"]) >= 1

            # Get session by ID
            resp = client.get(f"{_BASE}/{session_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["id"] == session_id

            # Update session
            resp = client.patch(f"{_BASE}/{session_id}", headers=hdrs, json={"note": "更新備註"})
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["note"] == "更新備註"

            # Delete session
            resp = client.delete(f"{_BASE}/{session_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"] is True
    finally:
        asyncio.run(drop_schema())
