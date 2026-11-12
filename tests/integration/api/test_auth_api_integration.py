from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Never, cast
from urllib.parse import parse_qs, urlparse

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient, Response

from app.api.dependencies.providers.services import get_auth_service, get_email_sender
from app.api.dependencies.providers.use_cases import get_social_login_use_case
from app.core.config import settings
from app.core.exceptions import EmailSendError, GoogleOAuthUnavailableError, LogoutRevocationError
from app.features.auth.services import ResendEmailSender
from app.shared.constants import DEFAULT_ACTIVE_MODULES, ModuleCode

_BASE = settings.API_V1_STR
_PASSWORD = "Password123"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@dataclass(frozen=True, slots=True)
class CapturedEmail:
    to_email: str
    verify_link: str


class CapturedEmailSender(ResendEmailSender):
    def __init__(self) -> None:
        self.captured: list[CapturedEmail] = []
        self.fail_next = False

    async def send_verification_email(self, to_email: str, verify_link: str) -> None:
        if self.fail_next:
            self.fail_next = False
            raise EmailSendError()
        self.captured.append(CapturedEmail(to_email=to_email, verify_link=verify_link))


class _FailingSocialLoginUseCase:
    async def execute(self, provider: str, code: str, state: str) -> Never:
        raise GoogleOAuthUnavailableError() from RuntimeError("UPSTREAM_DETAIL_CANARY")


def _provide_failing_social_login() -> _FailingSocialLoginUseCase:
    return _FailingSocialLoginUseCase()


class _FailingLogoutAuthService:
    async def logout(self, refresh_token: str, access_token: str | None = None) -> Never:
        raise LogoutRevocationError()


def _provide_failing_logout_auth_service() -> _FailingLogoutAuthService:
    return _FailingLogoutAuthService()


@pytest_asyncio.fixture(loop_scope="session")
async def auth_client(async_client: AsyncClient) -> AsyncIterator[AsyncClient]:
    """隔離 session-scoped client 的驗證 Cookie。"""
    async_client.cookies.clear()
    try:
        yield async_client
    finally:
        async_client.cookies.clear()


@pytest_asyncio.fixture(loop_scope="session")
async def captured_email_sender(transactional_app: FastAPI) -> AsyncIterator[CapturedEmailSender]:
    """攔截驗證信，並在測試結束後還原既有 dependency override。"""
    sender = CapturedEmailSender()
    previous_override = transactional_app.dependency_overrides.get(get_email_sender)

    def provide_captured_email_sender() -> CapturedEmailSender:
        return sender

    transactional_app.dependency_overrides[get_email_sender] = provide_captured_email_sender
    try:
        yield sender
    finally:
        if previous_override is None:
            transactional_app.dependency_overrides.pop(get_email_sender, None)
        else:
            transactional_app.dependency_overrides[get_email_sender] = previous_override


async def test_register_verify_login_refresh_logout_given_valid_registration_will_keep_tokens_in_cookies(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    register_response = await _register(
        auth_client,
        username="api_user_1",
        email="api_verify1@example.com",
    )
    verification_token = _assert_registration_contract(
        register_response,
        captured_email_sender,
        email="api_verify1@example.com",
    )

    _assert_verification_succeeds(await _verify(auth_client, verification_token))
    _assert_session_response(await _login(auth_client, username="api_user_1"))
    first_access = _required_cookie(auth_client, "access_token")
    first_refresh = _required_cookie(auth_client, "refresh_token")

    _assert_session_response(await _refresh(auth_client))
    refreshed_access = _required_cookie(auth_client, "access_token")
    refreshed_refresh = _required_cookie(auth_client, "refresh_token")
    assert refreshed_access != first_access
    assert refreshed_refresh != first_refresh

    logout_response = await auth_client.post(f"{_BASE}/auth/logout")
    assert _success_data(logout_response) == {"message": "已成功登出"}
    assert auth_client.cookies.get("access_token") is None
    assert auth_client.cookies.get("refresh_token") is None
    revoked = await auth_client.get(f"{_BASE}/users/me", headers={"Cookie": f"access_token={refreshed_access}"})
    assert revoked.status_code == 401


async def test_refresh_given_json_token_without_cookie_will_reject_it(auth_client: AsyncClient) -> None:
    response = await auth_client.post(
        f"{_BASE}/auth/refresh",
        json={"refresh_token": "body-token-must-be-ignored"},
    )

    assert response.status_code == 401
    assert response.json()["message"] == "缺少 refresh_token Cookie"


@pytest.mark.parametrize("completed", [False, True])
@pytest.mark.parametrize("username", ["KaiCase", "kaicase"])
async def test_register_given_username_case_variant_will_return_conflict(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
    completed: bool,
    username: str,
) -> None:
    registered = await _register(auth_client, username=username, email="case-first@example.com")
    token = _assert_registration_contract(registered, captured_email_sender, email="case-first@example.com")
    if completed:
        _assert_verification_succeeds(await _verify(auth_client, token))

    response = await _register(auth_client, username=username.swapcase(), email="case-second@example.com")

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    expected = "此使用者名稱已經被使用" if completed else "此使用者名稱已在等待驗證中，請稍後再試或使用其他名稱"
    assert response.json()["message"] == expected
    assert len(captured_email_sender.captured) == 1


@pytest.mark.parametrize("username", ["kaicase", "KAICASE", "kAiCaSe"])
async def test_login_given_username_case_variant_will_succeed_and_preserve_registered_case(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
    username: str,
) -> None:
    registered = await _register(auth_client, username="KaiCase", email="case-login@example.com")
    token = _assert_registration_contract(registered, captured_email_sender, email="case-login@example.com")
    _assert_verification_succeeds(await _verify(auth_client, token))

    response = await _login(auth_client, username=username)

    _assert_session_response(response)
    assert response.json()["data"]["user"]["username"] == "KaiCase"
    profile = await auth_client.get(f"{_BASE}/users/me")
    assert _success_data(profile)["username"] == "KaiCase"


async def test_protected_endpoint_given_only_authorization_header_will_reject_without_cookie(
    auth_client: AsyncClient,
) -> None:
    """Cookie-only 契約（ADR-0004）：只帶 Authorization Bearer header、無 Cookie 一律 401，不可被當成合法憑證來源。"""
    response = await auth_client.get(f"{_BASE}/users/me", headers={"Authorization": "Bearer not-a-real-token"})

    assert response.status_code == 401
    assert response.json()["message"] == "未提供認證 Cookie"


async def test_google_callback_given_upstream_failure_will_return_stable_redacted_503(
    auth_client: AsyncClient,
    transactional_app: FastAPI,
) -> None:
    previous_override = transactional_app.dependency_overrides.get(get_social_login_use_case)
    transactional_app.dependency_overrides[get_social_login_use_case] = _provide_failing_social_login
    try:
        response = await auth_client.post(
            f"{_BASE}/auth/google/callback",
            json={"code": "test-code", "state": "test-state"},
        )
    finally:
        if previous_override is None:
            transactional_app.dependency_overrides.pop(get_social_login_use_case, None)
        else:
            transactional_app.dependency_overrides[get_social_login_use_case] = previous_override

    assert response.status_code == 503
    assert response.headers.get_list("set-cookie") == []  # 失敗不得建立 session
    assert response.json()["code"] == "AUTH_GOOGLE_UNAVAILABLE"
    assert response.json()["message"] == "Google 登入服務暫時無法使用，請稍後再試"
    assert "UPSTREAM_DETAIL_CANARY" not in response.text
    schema = (await auth_client.get("/openapi.json")).json()
    callback_responses = schema["paths"][f"{_BASE}/auth/google/callback"]["post"]["responses"]
    # 503 保留 Google 專屬說明（route 宣告優先於全域通用 5xx）；500 僅為全域通用 DB／未預期錯誤
    assert callback_responses["503"]["description"] == "Google 外部 API 請求失敗"
    assert "外部服務" not in callback_responses["500"]["description"]


@pytest.mark.parametrize(
    "token",
    ["A" * 42, "A" * 44, "A" * 42 + "=", "A" * 42 + "/"],
)
async def test_complete_registration_given_invalid_token_shape_will_reject_before_token_lookup(
    auth_client: AsyncClient,
    token: str,
) -> None:
    response = await _verify(auth_client, token)

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_complete_registration_openapi_given_public_bounds_will_document_413_and_429(
    auth_client: AsyncClient,
) -> None:
    response = await auth_client.get("/openapi.json")

    assert response.status_code == 200
    responses = response.json()["paths"][f"{_BASE}/auth/complete-registration"]["post"]["responses"]
    assert {"413", "429", "422"}.issubset(responses)


async def test_auth_openapi_given_reachable_dependencies_will_document_full_response_matrix(
    auth_client: AsyncClient,
) -> None:
    """
    Login／Register／Resend／Google 端點實際掛了 Turnstile 與 Rate Limit dependency，文件須列出可達的 400／429／500。
    """
    openapi = (await auth_client.get("/openapi.json")).json()
    paths = openapi["paths"]

    login_responses = paths[f"{_BASE}/auth/login"]["post"]["responses"]
    assert {"400", "429", "500", "401", "422"}.issubset(login_responses)

    register_responses = paths[f"{_BASE}/users/register"]["post"]["responses"]
    assert {"400", "429", "500", "409", "422"}.issubset(register_responses)

    resend_responses = paths[f"{_BASE}/auth/resend-verification"]["post"]["responses"]
    assert {"400", "429", "500", "422"}.issubset(resend_responses)

    google_login_responses = paths[f"{_BASE}/auth/google/login"]["get"]["responses"]
    assert {"429", "500"}.issubset(google_login_responses)

    google_callback_responses = paths[f"{_BASE}/auth/google/callback"]["post"]["responses"]
    assert {"429", "503", "401", "422"}.issubset(google_callback_responses)

    logout_responses = paths[f"{_BASE}/auth/logout"]["post"]["responses"]
    assert "503" in logout_responses
    assert "429" in paths[f"{_BASE}/auth/refresh"]["post"]["responses"]


async def test_logout_openapi_given_optional_cookies_will_declare_anonymous_or_cookie_security(
    auth_client: AsyncClient,
) -> None:
    """logout：可不帶 Cookie 呼叫；可只帶 access、只帶 refresh 或兩者皆帶。"""
    openapi = (await auth_client.get("/openapi.json")).json()

    logout_operation = openapi["paths"][f"{_BASE}/auth/logout"]["post"]

    assert logout_operation["security"] == [
        {},
        {"RefreshTokenCookie": []},
        {"AccessTokenCookie": []},
        {"AccessTokenCookie": [], "RefreshTokenCookie": []},
    ]


async def test_refresh_openapi_given_cookie_only_contract_will_declare_cookie_security_scheme(
    auth_client: AsyncClient,
) -> None:
    """refresh 手動讀 Cookie 但先前沒有 Security dependency，generated operation 曾誤標成 Public。"""
    openapi = (await auth_client.get("/openapi.json")).json()

    refresh_operation = openapi["paths"][f"{_BASE}/auth/refresh"]["post"]
    security = refresh_operation.get("security")
    assert security, "refresh 應宣告 Cookie security scheme，不可再顯示為 Public"
    assert any("RefreshTokenCookie" in requirement for requirement in security)
    assert openapi["components"]["securitySchemes"]["RefreshTokenCookie"] == {
        "type": "apiKey",
        "in": "cookie",
        "name": "refresh_token",
    }


async def test_password_endpoints_given_73_utf8_bytes_will_reject_without_500(auth_client: AsyncClient) -> None:
    password = "Aa1" + "密" * 22 + "xxxx"
    requests = [
        (
            f"{_BASE}/auth/complete-registration",
            {"token": "A" * 43, "password": password},
        ),
        (
            f"{_BASE}/auth/login",
            {"username": "api_user_1", "password": password, "turnstile_token": "dummy"},
        ),
    ]

    for url, payload in requests:
        response = await auth_client.post(url, json=payload)
        assert response.status_code == 422
        assert response.json()["code"] == "VALIDATION_ERROR"


async def test_resend_verification_given_pending_registration_will_revoke_old_token(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    email = "api_verify2@example.com"
    register_response = await _register(
        auth_client,
        username="api_user_2",
        email=email,
    )
    old_token = _assert_registration_contract(register_response, captured_email_sender, email=email)

    resend_response = await _resend_verification(auth_client, email)
    new_token = _assert_resend_contract(resend_response, captured_email_sender, email=email)
    assert new_token != old_token
    _assert_verification_fails(await _verify(auth_client, old_token))
    _assert_verification_succeeds(await _verify(auth_client, new_token))
    _assert_session_response(await _login(auth_client, username="api_user_2"))


async def test_resend_verification_given_unknown_email_will_return_same_shape_as_pending(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    """反枚舉：查無 pending 註冊資料的 email 也回 200 且訊息與已存在時相同，不能寄信。"""
    response = await _resend_verification(auth_client, "no-such-pending@example.com")

    assert response.status_code == 200
    data = _success_data(response)
    assert data == {"message": "若該信箱有待驗證的註冊資料，系統已寄出驗證信"}
    assert len(captured_email_sender.captured) == 0


async def test_email_verification_lifecycle_given_pending_registration_will_block_login_and_consume_token_once(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    """驗證前不可登入且不發 Cookie；驗證 token 只能用一次；驗證後可登入。"""
    register = await _register(auth_client, username="api_pending_1", email="api_pending1@example.com")
    token = _assert_registration_contract(register, captured_email_sender, email="api_pending1@example.com")

    before_verify = await _login(auth_client, username="api_pending_1")
    assert before_verify.status_code == 401
    assert _auth_set_cookies(before_verify) == []

    _assert_verification_succeeds(await _verify(auth_client, token))
    _assert_verification_fails(await _verify(auth_client, token))
    _assert_session_response(await _login(auth_client, username="api_pending_1"))


@pytest.mark.parametrize("username", ["api_login_fail_1", "api_no_such_user"])
async def test_login_given_wrong_password_or_unknown_user_will_reject_without_auth_cookie(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
    username: str,
) -> None:
    """錯密碼與不存在帳號都回同樣的 401，且 response 不帶 auth Set-Cookie、jar 不新增 token。"""
    register = await _register(auth_client, username="api_login_fail_1", email="api_login_fail1@example.com")
    token = _assert_registration_contract(register, captured_email_sender, email="api_login_fail1@example.com")
    _assert_verification_succeeds(await _verify(auth_client, token))

    response = await auth_client.post(
        f"{_BASE}/auth/login",
        json={"username": username, "password": "WrongPassword999", "turnstile_token": "dummy"},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_FAILED"
    assert _auth_set_cookies(response) == []
    assert auth_client.cookies.get("access_token") is None


async def test_logout_given_revocation_failure_will_return_503_and_keep_cookies(
    auth_client: AsyncClient,
    transactional_app: FastAPI,
) -> None:
    """Redis 撤銷失敗回 503，不送出清除 Cookie 的 Set-Cookie，讓前端知道登出未完成。"""
    previous_override = transactional_app.dependency_overrides.get(get_auth_service)
    transactional_app.dependency_overrides[get_auth_service] = _provide_failing_logout_auth_service
    try:
        response = await auth_client.post(
            f"{_BASE}/auth/logout",
            headers={"Cookie": "access_token=a; refresh_token=r"},
        )
    finally:
        if previous_override is None:
            transactional_app.dependency_overrides.pop(get_auth_service, None)
        else:
            transactional_app.dependency_overrides[get_auth_service] = previous_override

    assert response.status_code == 503
    assert response.json()["code"] == "AUTH_LOGOUT_REVOCATION_FAILED"
    assert response.headers.get_list("set-cookie") == []


async def test_logout_given_no_cookie_or_access_only_will_follow_public_contract(auth_client: AsyncClient) -> None:
    """無 Cookie 冪等 200；只帶 access Cookie 也回 200 並清除 Cookie，不讓使用者卡住。"""
    anonymous = await auth_client.post(f"{_BASE}/auth/logout")
    access_only = await auth_client.post(f"{_BASE}/auth/logout", headers={"Cookie": "access_token=a"})

    assert _success_data(anonymous) == {"message": "已成功登出"}
    assert _success_data(access_only) == {"message": "已成功登出"}
    cleared = access_only.headers.get_list("set-cookie")
    assert any(c.startswith("access_token=") for c in cleared)
    assert any(c.startswith("refresh_token=") for c in cleared)


async def test_register_given_send_failure_will_release_reservation_and_recover_by_retry(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    """寄信失敗釋放該次保留，同一帳號與信箱可直接重新註冊。"""
    captured_email_sender.fail_next = True
    failed = await _register(auth_client, username="api_send_fail_1", email="api_send_fail1@example.com")
    assert failed.status_code >= 500
    assert captured_email_sender.captured == []

    retried = await _register(auth_client, username="api_send_fail_1", email="api_send_fail1@example.com")
    assert retried.status_code == 200
    token = _extract_token_from_verify_link(captured_email_sender.captured[-1].verify_link)

    _assert_verification_succeeds(await _verify(auth_client, token))
    _assert_session_response(await _login(auth_client, username="api_send_fail_1"))


async def test_resend_given_send_failure_will_leave_only_latest_token_valid(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    """重寄失敗後再次重寄，只有最新寄出的 token 有效，最初的 token 已失效。"""
    register = await _register(auth_client, username="api_resend_fail_1", email="api_resend_fail1@example.com")
    first_token = _assert_registration_contract(register, captured_email_sender, email="api_resend_fail1@example.com")

    captured_email_sender.fail_next = True
    # 寄信在背景任務執行：回應已先送出（response already started），ASGITransport 會在其後重新拋出背景例外
    with pytest.raises(RuntimeError, match="response already started"):
        await _resend_verification(auth_client, "api_resend_fail1@example.com")
    retried = await _resend_verification(auth_client, "api_resend_fail1@example.com")
    assert retried.status_code == 200
    latest_token = _extract_token_from_verify_link(captured_email_sender.captured[-1].verify_link)

    _assert_verification_fails(await _verify(auth_client, first_token))
    _assert_verification_succeeds(await _verify(auth_client, latest_token))


async def test_register_verify_login_given_default_module_under_maintenance_will_still_grant_it(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    """預設授權依模組目錄發放，不看 is_active。維護中（is_active=False）註冊的新使用者仍取得
    完整預設模組，可用性由 require_module 在請求時回 503，重新啟用後即可使用（ADR-0010）。"""
    maintained = ModuleCode.BODY_METRIC
    admin_headers = await _admin_headers(auth_client)
    modules = _success_list(await auth_client.get(f"{_BASE}/admin/modules/", headers=admin_headers))
    module_id = next(m["id"] for m in modules if m["code"] == maintained.value)
    patch = await auth_client.patch(
        f"{_BASE}/admin/modules/{module_id}", headers=admin_headers, json={"is_active": False}
    )
    assert patch.status_code == 200

    register = await _register(auth_client, username="api_defaults_1", email="api_defaults1@example.com")
    token = _assert_registration_contract(register, captured_email_sender, email="api_defaults1@example.com")
    _assert_verification_succeeds(await _verify(auth_client, token))
    login = await _login(auth_client, username="api_defaults_1")

    user = _success_data(login)["user"]
    assert isinstance(user, dict)
    assert set(user["active_modules"]) == {code.value for code in DEFAULT_ACTIVE_MODULES}


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        f"{_BASE}/auth/login",
        json={
            "username": settings.PROJECT.init_admin.username,
            "password": settings.PROJECT.init_admin.password.get_secret_value(),
            "turnstile_token": "dummy",
        },
    )
    access_token = response.cookies.get("access_token")
    client.cookies.clear()
    assert access_token
    return {"Cookie": f"access_token={access_token}"}


def _success_list(response: Response) -> list[dict[str, object]]:
    body = _json_object(response)
    data = body.get("data")
    assert isinstance(data, list)
    return cast(list[dict[str, object]], data)


def _auth_set_cookies(response: Response) -> list[str]:
    return [
        header
        for header in response.headers.get_list("set-cookie")
        if header.startswith(("access_token=", "refresh_token="))
    ]


async def _register(
    client: AsyncClient,
    *,
    username: str,
    email: str,
) -> Response:
    return await client.post(
        f"{_BASE}/users/register",
        json={
            "username": username,
            "email": email,
            "turnstile_token": "dummy",
        },
    )


async def _resend_verification(client: AsyncClient, email: str) -> Response:
    return await client.post(
        f"{_BASE}/auth/resend-verification",
        json={"email": email, "turnstile_token": "dummy"},
    )


async def _verify(client: AsyncClient, token: str, password: str = _PASSWORD) -> Response:
    """信箱驗證後在同一頁由本人設定密碼，完成註冊。"""
    return await client.post(f"{_BASE}/auth/complete-registration", json={"token": token, "password": password})


def _assert_registration_contract(
    response: Response,
    sender: CapturedEmailSender,
    *,
    email: str,
) -> str:
    data = _success_data(response)
    assert "驗證信已寄出" in _required_str(data, "message")
    assert len(sender.captured) == 1
    captured = sender.captured[0]
    assert captured.to_email == email
    return _extract_token_from_verify_link(captured.verify_link)


def _assert_resend_contract(
    response: Response,
    sender: CapturedEmailSender,
    *,
    email: str,
) -> str:
    data = _success_data(response)
    assert "已寄出驗證信" in _required_str(data, "message")
    assert len(sender.captured) == 2
    captured = sender.captured[1]
    assert captured.to_email == email
    return _extract_token_from_verify_link(captured.verify_link)


def _assert_verification_succeeds(response: Response) -> None:
    data = _success_data(response)
    assert "註冊完成" in _required_str(data, "message")


def _assert_verification_fails(response: Response) -> None:
    assert response.status_code == 401
    body = _json_object(response)
    assert body.get("result") is False
    assert body.get("code") == "AUTH_FAILED"
    assert body.get("data") is None
    assert "驗證連結無效" in _required_str(body, "message")


async def _login(client: AsyncClient, *, username: str) -> Response:
    return await client.post(
        f"{_BASE}/auth/login",
        json={"username": username, "password": _PASSWORD, "turnstile_token": "dummy"},
    )


async def _refresh(client: AsyncClient) -> Response:
    return await client.post(f"{_BASE}/auth/refresh")


def _assert_session_response(response: Response) -> None:
    data = _success_data(response)
    assert set(data) == {"user"}
    user = data["user"]
    assert isinstance(user, dict)
    assert "access_token" not in user
    assert "refresh_token" not in user
    set_cookies = "\n".join(response.headers.get_list("set-cookie")).lower()
    assert "httponly" in set_cookies
    assert "samesite=lax" in set_cookies


def _required_cookie(client: AsyncClient, key: str) -> str:
    value = client.cookies.get(key)
    assert value
    return value


def _extract_token_from_verify_link(verify_link: str) -> str:
    values = parse_qs(urlparse(verify_link).query).get("token")
    assert values
    token = values[0]
    assert token
    return token


def _success_data(response: Response) -> dict[str, object]:
    assert response.status_code == 200
    body = _json_object(response)
    assert {key: body.get(key) for key in ("result", "code", "message")} == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
    }
    data = body.get("data")
    assert isinstance(data, dict)
    assert all(isinstance(key, str) for key in data)
    return cast(dict[str, object], data)


def _json_object(response: Response) -> dict[str, object]:
    body: object = response.json()
    assert isinstance(body, dict)
    assert all(isinstance(key, str) for key in body)
    return cast(dict[str, object], body)


def _required_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    assert isinstance(value, str)
    assert value
    return value


async def test_complete_registration_given_registrant_preset_password_will_only_accept_verifiers_password(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    """他人用你的 Email 發起註冊時送的密碼會被忽略；只有點擊驗證信的人設定的密碼能登入。"""
    email = "api_s3_victim@example.com"
    attacker_password = "Attacker123"
    victim_password = "Victim12345"
    register = await auth_client.post(
        f"{_BASE}/users/register",
        json={"username": "api_s3_user", "email": email, "password": attacker_password, "turnstile_token": "dummy"},
    )
    token = _assert_registration_contract(register, captured_email_sender, email=email)

    _assert_verification_succeeds(await _verify(auth_client, token, victim_password))

    async def _login(password: str) -> Response:
        return await auth_client.post(
            f"{_BASE}/auth/login",
            json={"username": "api_s3_user", "password": password, "turnstile_token": "dummy"},
        )

    assert (await _login(attacker_password)).status_code == 401
    assert (await _login(victim_password)).status_code == 200


@pytest.mark.parametrize("password", ["Short1", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHere"])
async def test_complete_registration_given_weak_password_will_reject_and_keep_pending_token_usable(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
    password: str,
) -> None:
    register = await _register(auth_client, username="api_weak_pw", email="api_weak_pw@example.com")
    token = _assert_registration_contract(register, captured_email_sender, email="api_weak_pw@example.com")

    rejected = await _verify(auth_client, token, password)

    assert rejected.status_code == 422
    assert rejected.json()["code"] == "VALIDATION_ERROR"
    _assert_verification_succeeds(await _verify(auth_client, token))
