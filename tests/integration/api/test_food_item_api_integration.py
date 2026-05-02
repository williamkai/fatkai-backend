from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.shared.constants import ModuleCode
from app.core.factory import create_app

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_BASE = f"{settings.API_V1_STR}/food-items"
_MODULE = ModuleCode.FOOD_LIB


def test_food_item_requires_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="food_no_module",
                email="food_no_module@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="food_no_module", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())


def test_food_item_crud_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="food_user",
                email="food_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="food_user", password="password123")
            hdrs = auth_headers(token)

            # Create
            resp = client.post(
                _BASE + "/",
                headers=hdrs,
                json={
                    "name": "雞胸肉",
                    "calories": 165.0,
                    "protein": 31.0,
                    "fat": 3.6,
                    "carbohydrates": 0.0,
                    "brand": "新鮮",
                    "serving_amount": 100.0,
                    "serving_unit": "g",
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            food_id = body["data"]["id"]
            assert body["data"]["name"] == "雞胸肉"
            assert body["data"]["calories"] == 165.0

            # List
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert len(body["data"]["items"]) >= 1

            # Get by ID
            resp = client.get(f"{_BASE}/{food_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["id"] == food_id

            # Update
            resp = client.patch(f"{_BASE}/{food_id}", headers=hdrs, json={"calories": 160.0})
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["calories"] == 160.0

            # Delete
            resp = client.delete(f"{_BASE}/{food_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"] is True
    finally:
        asyncio.run(drop_schema())
