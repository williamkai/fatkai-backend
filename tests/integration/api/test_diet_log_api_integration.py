from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.database.postgres import AsyncSessionLocal, engine
from app.models import FoodItem
from app.shared.constants import DIET_LOG_BATCH_MAX_ITEMS, ModuleCode

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_BASE = f"{settings.API_V1_STR}/diet-logs"
_MODULE = ModuleCode.DIET_LOG


async def _seed_food_item() -> int:
    """直接在 DB 建立一個 FoodItem 供 DietLog 使用，不需要 FOOD_LIB 模組授權。"""
    async with AsyncSessionLocal() as session:
        food = FoodItem(
            name="測試食物",
            calories=200.0,
            protein=10.0,
            fat=5.0,
            carbohydrates=30.0,
            is_public=True,
        )
        session.add(food)
        await session.commit()
        await session.refresh(food)
        food_id = food.id

    await engine.dispose()
    return food_id


def test_diet_log_requires_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="diet_no_module",
                email="diet_no_module@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="diet_no_module", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())


def test_diet_log_crud_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="diet_user",
                email="diet_user@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )
        food_id = asyncio.run(_seed_food_item())

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="diet_user", password="password123")
            hdrs = auth_headers(token)

            # Create
            resp = client.post(
                _BASE + "/",
                headers=hdrs,
                json={"food_item_id": food_id, "serving_count": 1.5, "meal_type": "lunch"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            log_id = body["data"]["id"]
            assert body["data"]["serving_count"] == 1.5
            assert body["data"]["meal_type"] == "lunch"

            # List
            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert len(body["data"]["items"]) >= 1

            # Update
            resp = client.patch(f"{_BASE}/{log_id}", headers=hdrs, json={"serving_count": 2.0})
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"]["serving_count"] == 2.0

            # Delete
            resp = client.delete(f"{_BASE}/{log_id}", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True
            assert body["data"] is True
    finally:
        asyncio.run(drop_schema())


def test_diet_log_batch_given_over_max_items_will_return_422() -> None:
    """M-R3-12：batch items 超過上限應回 422。"""
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="diet_batch_limit",
                email="diet_batch_limit@example.com",
                password="password123",
                module_code=_MODULE,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="diet_batch_limit", password="password123")
            hdrs = auth_headers(token)
            items = [
                {"food_item_id": 1, "serving_count": 1.0, "meal_type": "lunch"}
                for _ in range(DIET_LOG_BATCH_MAX_ITEMS + 1)
            ]
            resp = client.post(f"{_BASE}/batch", headers=hdrs, json={"items": items})
            assert resp.status_code == 422
    finally:
        asyncio.run(drop_schema())
