from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.shared.constants import (
    FinanceAccountNature,
    FinanceAccountType,
    FinanceBudgetPeriodType,
    FinanceCategoryType,
    FinanceGoalStatus,
    FinanceTransactionType,
    ModuleCode,
)

from .helpers import auth_headers, create_schema, drop_schema, login, seed_user_with_module

_BASE = f"{settings.API_V1_STR}/options"
_FINANCE_KEYS = (
    "account_types",
    "account_natures",
    "category_types",
    "transaction_types",
    "budget_period_types",
    "goal_statuses",
)


def _expected_finance_options() -> dict[str, list[str]]:
    return {
        "account_types": [t.value for t in FinanceAccountType],
        "account_natures": [n.value for n in FinanceAccountNature],
        "category_types": [t.value for t in FinanceCategoryType],
        "transaction_types": [t.value for t in FinanceTransactionType],
        "budget_period_types": [t.value for t in FinanceBudgetPeriodType],
        "goal_statuses": [s.value for s in FinanceGoalStatus],
    }


def test_get_options_requires_auth_401() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            for path in (_BASE + "/", _BASE + "/finance"):
                resp = client.get(path)
                assert resp.status_code == 401
    finally:
        asyncio.run(drop_schema())


def test_get_all_options_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    expected_finance = _expected_finance_options()

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="options_user",
                email="options_user@example.com",
                password="password123",
                module_code=ModuleCode.NOTE,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="options_user", password="password123")
            hdrs = auth_headers(token)

            resp = client.get(_BASE + "/", headers=hdrs)
            assert resp.status_code == 200
            body = resp.json()
            assert body["result"] is True

            finance = body["data"]["finance"]
            assert set(finance.keys()) == set(_FINANCE_KEYS)
            assert finance == expected_finance
    finally:
        asyncio.run(drop_schema())


def test_get_finance_options_matches_all_options_finance_block() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        asyncio.run(create_schema())
        asyncio.run(
            seed_user_with_module(
                username="options_finance_user",
                email="options_finance_user@example.com",
                password="password123",
                module_code=ModuleCode.NOTE,
                grant_module=False,
            )
        )

        app = create_app()
        app.dependency_overrides[ResendEmailSender] = lambda: None

        with TestClient(app) as client:
            token = login(client, username="options_finance_user", password="password123")
            hdrs = auth_headers(token)

            all_resp = client.get(_BASE + "/", headers=hdrs)
            assert all_resp.status_code == 200
            finance_from_all = all_resp.json()["data"]["finance"]

            finance_resp = client.get(_BASE + "/finance", headers=hdrs)
            assert finance_resp.status_code == 200
            finance_body = finance_resp.json()
            assert finance_body["result"] is True
            assert finance_body["data"] == finance_from_all
    finally:
        asyncio.run(drop_schema())
