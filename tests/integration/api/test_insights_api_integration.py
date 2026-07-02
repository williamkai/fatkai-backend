from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.shared.constants import ModuleCode

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module, seed_user_with_modules

_BASE = f"{settings.API_V1_STR}/insights/energy-balance"
_PARAMS = {"start_date": "2026-06-01", "end_date": "2026-06-07"}


def test_energy_balance_requires_diet_log_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="insights_body_only",
                email="insights_body_only@example.com",
                password="password123",
                module_code=ModuleCode.BODY_METRIC,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="insights_body_only", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE, headers=hdrs, params=_PARAMS)
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())


def test_energy_balance_requires_body_metric_module_403() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="insights_diet_only",
                email="insights_diet_only@example.com",
                password="password123",
                module_code=ModuleCode.DIET_LOG,
                grant_module=True,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="insights_diet_only", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE, headers=hdrs, params=_PARAMS)
            assert resp.status_code == 403
    finally:
        asyncio.run(drop_schema())


def test_energy_balance_allows_diet_and_body_metric_modules() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_modules(
                username="insights_both",
                email="insights_both@example.com",
                password="password123",
                module_codes=[ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC],
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="insights_both", password="password123")
            hdrs = auth_headers(token)
            resp = client.get(_BASE, headers=hdrs, params=_PARAMS)
            assert resp.status_code == 200
            assert resp.json()["result"] is True
    finally:
        asyncio.run(drop_schema())
