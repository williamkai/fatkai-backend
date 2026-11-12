"""隔離外部資源，驗證 CAPTCHA guard 的契約與執行順序。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Never, get_args
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.params import Depends

from app.api.dependencies import LoginRateLimitDep, RegisterRateLimitDep, ResendVerificationRateLimitDep
from app.api.dependencies.providers.integrations import get_turnstile_client
from app.api.dependencies.providers.services import get_auth_service, get_email_verification_service
from app.core.exceptions.handler import register_exception_handlers
from app.core.exceptions.types import ExternalServiceError, RateLimitError, TurnstileVerificationError
from app.core.factory import create_app
from app.features.auth.schemas.auth_schema import LoginRequest, ResendVerificationRequest
from app.features.auth.services.auth_service import AuthService
from app.features.auth.services.email_verification_service import EmailVerificationService
from app.features.user.schemas.user_schema import UserCreate
from app.integrations.turnstile.client import TurnstileClient
from app.shared.base_schema import AutoSchema

pytestmark = pytest.mark.unit


@dataclass(frozen=True)
class RouteCase:
    path: str
    body: dict[str, str]
    schema: type[AutoSchema]


_CASES = (
    RouteCase(
        "/v1/auth/login", {"username": "someone", "password": "Secret123", "turnstile_token": "token"}, LoginRequest
    ),
    RouteCase(
        "/v1/users/register",
        {"username": "someone", "email": "user@example.com", "turnstile_token": "token"},
        UserCreate,
    ),
    RouteCase(
        "/v1/auth/resend-verification",
        {"email": "user@example.com", "turnstile_token": "token"},
        ResendVerificationRequest,
    ),
)
_CONTRACT = Path(__file__).resolve().parents[1] / "integrations/turnstile/openapi_contract.json"
_REMOTE_IP = "203.0.113.79"


@dataclass
class GuardHarness:
    app: FastAPI
    turnstile: AsyncMock
    auth: AsyncMock
    email: AsyncMock
    events: list[str] = field(default_factory=list)
    rate_limited: bool = False


@pytest.fixture
def guard_harness() -> GuardHarness:
    harness = GuardHarness(
        create_app(),
        AsyncMock(spec=TurnstileClient),
        AsyncMock(spec=AuthService),
        AsyncMock(spec=EmailVerificationService),
    )

    async def rate_limit() -> None:
        harness.events.append("rate_limit")
        if harness.rate_limited:
            raise RateLimitError()

    async def verify(*, token: str, remote_ip: str) -> None:
        harness.events.append("turnstile")

    async def service_reached(*_args: object, **_kwargs: object) -> Never:
        harness.events.append("service")
        raise ExternalServiceError(message="SERVICE_REACHED")

    harness.turnstile.verify.side_effect = verify
    harness.auth.login.side_effect = service_reached
    harness.email.register_user_with_email_verification.side_effect = service_reached
    harness.email.prepare_resend_verification.side_effect = service_reached
    harness.app.dependency_overrides[get_turnstile_client] = lambda: harness.turnstile
    harness.app.dependency_overrides[get_auth_service] = lambda: harness.auth
    harness.app.dependency_overrides[get_email_verification_service] = lambda: harness.email
    for alias in (LoginRateLimitDep, RegisterRateLimitDep, ResendVerificationRateLimitDep):
        dependency = next(item for item in get_args(alias) if isinstance(item, Depends))
        assert dependency.dependency is not None
        harness.app.dependency_overrides[dependency.dependency] = rate_limit
    return harness


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.path)
async def test_guard_given_rate_limited_request_will_skip_turnstile_and_service(
    guard_harness: GuardHarness, case: RouteCase
) -> None:
    guard_harness.rate_limited = True
    response = await _post(guard_harness.app, case.path, case.body)

    assert response.status_code == 429
    assert response.json()["code"] == RateLimitError.code
    assert guard_harness.events == ["rate_limit"]
    guard_harness.turnstile.verify.assert_not_awaited()
    _assert_services_not_called(guard_harness)


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.path)
async def test_guard_given_valid_body_will_verify_after_rate_limit_before_service(
    guard_harness: GuardHarness, case: RouteCase
) -> None:
    response = await _post(guard_harness.app, case.path, case.body)

    assert response.status_code == 500
    assert response.json()["message"] == "SERVICE_REACHED"
    assert guard_harness.events == ["rate_limit", "turnstile", "service"]
    guard_harness.turnstile.verify.assert_awaited_once_with(token="token", remote_ip=_REMOTE_IP)
    service = guard_harness.auth if case.schema is LoginRequest else guard_harness.email
    call = service.mock_calls[-1]
    assert len(call.args) == 1
    if case.schema is ResendVerificationRequest:
        assert call.args[0] == "user@example.com"
    else:
        assert isinstance(call.args[0], case.schema)


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.path)
async def test_guard_given_rejected_captcha_will_preserve_error_and_skip_service(
    guard_harness: GuardHarness, case: RouteCase
) -> None:
    guard_harness.turnstile.verify.side_effect = TurnstileVerificationError(
        data={"error_codes": ["invalid-input-response"]}
    )
    response = await _post(guard_harness.app, case.path, case.body)

    assert response.status_code == 400
    assert response.json() == {
        "result": False,
        "code": "TURNSTILE_FAILED",
        "message": "人機驗證失敗，請重新驗證",
        "data": {"error_codes": ["invalid-input-response"]},
    }
    _assert_services_not_called(guard_harness)


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.path)
@pytest.mark.parametrize("invalid", ["missing", "empty_token", "embedded", "wrong_type"])
async def test_guard_given_invalid_body_will_preserve_legacy_422_envelope(
    guard_harness: GuardHarness, case: RouteCase, invalid: str
) -> None:
    body: dict[str, object] = dict(case.body)
    if invalid == "missing":
        body = {}
    elif invalid == "embedded":
        body = {"data": body}
    else:
        body["turnstile_token"] = "" if invalid == "empty_token" else 123
    expected = await _post(_legacy_body_app(case.schema), case.path, body)
    actual = await _post(guard_harness.app, case.path, body)

    assert expected.status_code == actual.status_code == 422
    assert actual.json() == expected.json()
    guard_harness.turnstile.verify.assert_not_awaited()
    _assert_services_not_called(guard_harness)


def test_guard_given_refactored_routes_will_preserve_openapi_request_bodies_and_responses() -> None:
    spec = create_app().openapi()
    baseline = json.loads(_CONTRACT.read_text(encoding="utf-8"))
    actual = {
        case.path: {key: spec["paths"][case.path]["post"][key] for key in ("requestBody", "responses")}
        for case in _CASES
    }
    assert json.dumps(actual, sort_keys=True) == json.dumps(baseline, sort_keys=True)


async def _post(app: FastAPI, path: str, body: object) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, client=(_REMOTE_IP, 8123))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=body)


def _legacy_body_app(schema: type[AutoSchema]) -> FastAPI:
    """保留重構前由 handler 直接宣告單一 body model 的驗證方式。"""
    app = FastAPI()
    register_exception_handlers(app)

    async def original(data: AutoSchema) -> None:
        return None

    original.__annotations__["data"] = schema
    app.add_api_route("/{path:path}", original, methods=["POST"])
    return app


def _assert_services_not_called(harness: GuardHarness) -> None:
    harness.auth.login.assert_not_awaited()
    harness.email.register_user_with_email_verification.assert_not_awaited()
    harness.email.prepare_resend_verification.assert_not_awaited()
