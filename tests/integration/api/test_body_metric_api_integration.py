from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.shared.constants import ModuleCode

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_BASE = f"{settings.API_V1_STR}/body-metrics"
_MODULE = ModuleCode.BODY_METRIC


def test_body_metric_requires_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="bm_no_module",
                email="bm_no_module@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="bm_no_module", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())


def test_body_metric_crud_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="bm_user",
                email="bm_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="bm_user", password="password123")
            hdrs = auth_headers(token)

            # Create
            resp = client.post(_BASE + "/", headers=hdrs, json={"weight": 70.5, "height": 175.0, "body_fat": 15.0})
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            record_id = body["data"]["id"]
            assert body["data"]["weight"] == 70.5

            # List
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert len(body["data"]["items"]) >= 1

            # Latest
            resp = client.get(_BASE + "/latest", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["weight"] == 70.5

            # Update
            resp = client.patch(f"{_BASE}/{record_id}", headers=hdrs, json={"weight": 71.0})
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["weight"] == 71.0

            # Delete
            resp = client.delete(f"{_BASE}/{record_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"] is True
    finally:
        asyncio.run(drop_schema())
