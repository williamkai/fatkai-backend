from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
from app.utils.date_utils import now_utc
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_BASE_ERRORS = frozenset({"401", "403", "422"})
_AUTH_QUERY_ERRORS = frozenset({"401", "422"})
_ITEM_ERRORS = frozenset({"401", "403", "404", "422"})
_BUSINESS_WRITE_ERRORS = frozenset({"400", "401", "403", "404", "422"})
_CONFLICT_WRITE_ERRORS = frozenset({"400", "401", "403", "404", "409", "422"})
_ITEM_CONFLICT_ERRORS = frozenset({"401", "403", "404", "409", "422"})
_RATE_LIMITED_BUSINESS_WRITE_ERRORS = _BUSINESS_WRITE_ERRORS | {"429"}
# 由 factory 在 api_router 層統一宣告，每個 operation 都應帶有
_SERVER_ERRORS = frozenset({"500", "503"})
_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete"})

_ERROR_CONTRACTS = (
    ("/v1/finance/accounts/", "get", _BASE_ERRORS),
    ("/v1/finance/accounts/", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}", "get", _ITEM_ERRORS),
    ("/v1/finance/accounts/{account_id}", "patch", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}", "delete", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}/partition", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}/close", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}/reactivate", "post", _ITEM_CONFLICT_ERRORS),
    ("/v1/finance/transactions/", "get", _BASE_ERRORS),
    ("/v1/finance/transactions/", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/transactions/{tx_id}", "get", _ITEM_ERRORS),
    ("/v1/finance/transactions/{tx_id}", "patch", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/transactions/{tx_id}", "delete", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/categories/", "get", _BASE_ERRORS),
    ("/v1/finance/categories/", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/categories/{category_id}", "get", _ITEM_ERRORS),
    ("/v1/finance/categories/{category_id}", "patch", frozenset({"401", "403", "404", "409", "422"})),
    ("/v1/finance/categories/{category_id}", "delete", frozenset({"401", "403", "404", "409", "422"})),
    ("/v1/finance/budgets/", "get", _BASE_ERRORS),
    ("/v1/finance/budgets/", "post", _RATE_LIMITED_BUSINESS_WRITE_ERRORS),
    ("/v1/finance/budgets/summaries", "get", _BASE_ERRORS),
    ("/v1/finance/budgets/{budget_id}", "get", _ITEM_ERRORS),
    ("/v1/finance/budgets/{budget_id}/summary", "get", _ITEM_ERRORS),
    ("/v1/finance/budgets/{budget_id}", "patch", _RATE_LIMITED_BUSINESS_WRITE_ERRORS),
    ("/v1/finance/budgets/{budget_id}", "delete", _ITEM_ERRORS),
    ("/v1/finance/goals/", "get", _BASE_ERRORS),
    ("/v1/finance/goals/", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/goals/{goal_id}", "get", _ITEM_ERRORS),
    ("/v1/finance/goals/{goal_id}", "patch", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/goals/{goal_id}", "delete", _ITEM_ERRORS),
    ("/v1/food-items/{food_id}", "patch", frozenset({"400", "401", "403", "404", "409", "422"})),
    ("/v1/diet-logs/batch", "post", frozenset({"400", "401", "403", "404", "409", "422", "429"})),
    ("/v1/workout-logs/", "post", frozenset({"401", "403", "404", "409", "422", "429"})),
    ("/v1/workout-logs/{session_id}", "patch", frozenset({"400", "401", "403", "404", "409", "422", "429"})),
    ("/v1/notes/{note_id}/comments/{comment_id}", "delete", frozenset({"401", "403", "404", "422", "429"})),
    ("/v1/admin/notes/pending/{note_id}", "get", _ITEM_ERRORS),
    ("/v1/date-invites/guest/view", "get", frozenset({"401", "404", "422", "429"})),
    ("/v1/date-invites/guest/response", "post", frozenset({"400", "401", "404", "422", "429"})),
    ("/v1/date-invites/guest/rsvp", "post", frozenset({"400", "401", "404", "422", "429"})),
    ("/v1/date-invites/locations/{location_id}", "delete", _ITEM_CONFLICT_ERRORS),
    ("/v1/date-invites/{invite_id}/finalized-location", "patch", _ITEM_ERRORS),
    ("/v1/life-calculator/people/", "get", frozenset({"401"})),
    ("/v1/life-calculator/people/sync", "get", _AUTH_QUERY_ERRORS),
    ("/v1/life-calculator/people/", "post", frozenset({"400", "401", "422"})),
    ("/v1/life-calculator/people/{person_id}", "patch", frozenset({"401", "404", "422"})),
    ("/v1/life-calculator/people/{person_id}", "delete", frozenset({"401", "404", "422"})),
    ("/v1/life-calculator/goals/", "get", _AUTH_QUERY_ERRORS),
    ("/v1/life-calculator/goals/sync", "get", _AUTH_QUERY_ERRORS),
    ("/v1/life-calculator/goals/", "post", frozenset({"400", "401", "422"})),
    ("/v1/life-calculator/goals/{goal_id}", "patch", frozenset({"400", "401", "404", "422"})),
    ("/v1/life-calculator/goals/{goal_id}", "delete", frozenset({"401", "404", "422"})),
    # Chat
    ("/v1/chat/rooms", "get", _AUTH_QUERY_ERRORS),
    ("/v1/chat/rooms", "post", frozenset({"401", "403", "422", "429"})),
    ("/v1/chat/rooms/{room_id}", "get", frozenset({"401", "404", "422"})),
    ("/v1/chat/rooms/{room_id}", "patch", frozenset({"400", "401", "403", "404", "422"})),
    ("/v1/chat/rooms/{room_id}", "delete", _ITEM_ERRORS),
    ("/v1/chat/rooms/{room_id}/me", "patch", frozenset({"401", "403", "404", "409", "422"})),
    ("/v1/chat/rooms/{room_id}/members/{user_id}", "delete", _ITEM_CONFLICT_ERRORS),
    ("/v1/chat/rooms/{room_id}/members", "get", _ITEM_ERRORS),
    ("/v1/chat/rooms/{room_id}/members/{user_id}/unban", "post", _ITEM_CONFLICT_ERRORS),
    ("/v1/chat/rooms/{room_id}/messages", "get", _ITEM_ERRORS),
    # Notification
    ("/v1/notifications/subscriptions", "post", _AUTH_QUERY_ERRORS | {"429"}),
    ("/v1/notifications/subscriptions", "delete", _AUTH_QUERY_ERRORS),
    # Image Transform
    ("/v1/image-transforms/options", "get", frozenset({"401", "403"})),
    ("/v1/image-transforms", "post", frozenset({"400", "401", "403", "404", "422", "429"})),
    ("/v1/image-transforms", "get", frozenset({"401", "403", "422"})),
    ("/v1/image-transforms/{job_id}", "get", _ITEM_ERRORS),
    ("/v1/admin/image-transform/styles", "get", frozenset({"401", "403"})),
    ("/v1/admin/image-transform/styles", "post", frozenset({"400", "401", "403", "409", "422"})),
    ("/v1/admin/image-transform/styles/{style_id}", "patch", frozenset({"400", "401", "403", "404", "409", "422"})),
    ("/v1/admin/image-transform/styles/{style_id}", "delete", _ITEM_ERRORS),
    ("/v1/admin/image-transform/models", "get", frozenset({"401", "403"})),
    ("/v1/admin/image-transform/trials", "post", frozenset({"400", "401", "403", "409", "422"})),
    ("/v1/body-metrics/", "post", frozenset({"400", "401", "403", "409", "422"})),
    ("/v1/body-metrics/{log_id}", "patch", frozenset({"400", "401", "403", "404", "422"})),
)


@pytest.mark.parametrize(("path", "method", "expected"), _ERROR_CONTRACTS)
async def test_openapi_error_contract_given_endpoint_will_match_runtime_statuses(
    async_client: AsyncClient,
    path: str,
    method: str,
    expected: frozenset[str],
) -> None:
    schema = (await async_client.get("/openapi.json")).json()
    responses = schema["paths"][path][method]["responses"]

    assert set(responses).difference({"200"}) == expected | _SERVER_ERRORS


async def test_openapi_error_contract_given_any_v1_operation_will_declare_server_errors(
    async_client: AsyncClient,
) -> None:
    """所有 /v1 HTTP operation 都應宣告通用 500／503，避免逐一維護時遺漏。"""
    schema = (await async_client.get("/openapi.json")).json()
    missing = [
        f"{method.upper()} {path}"
        for path, operations in schema["paths"].items()
        if path.startswith("/v1/")
        for method, operation in operations.items()
        if method in _HTTP_METHODS and not _SERVER_ERRORS.issubset(operation["responses"])
    ]

    assert missing == []


async def test_openapi_guest_response_given_404_will_document_token_and_location_cases(
    async_client: AsyncClient,
) -> None:
    """同一個 404 response 要同時保留 token 無效與地點不屬於此任務兩個範例。"""
    schema = (await async_client.get("/openapi.json")).json()
    examples = schema["paths"]["/v1/date-invites/guest/response"]["post"]["responses"]["404"]["content"][
        "application/json"
    ]["examples"]

    assert set(examples) == {"token 不存在", "地點不存在"}


async def test_openapi_422_given_validation_error_will_document_error_list_and_match_runtime(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """422 範例的 data 為錯誤清單，與實際 validation handler 回應同型別。"""
    schema = (await async_client.get("/openapi.json")).json()
    documented = schema["paths"]["/v1/date-invites/guest/response"]["post"]["responses"]["422"]["content"][
        "application/json"
    ]["example"]
    token = await _create_guest_token(async_client, api_user_factory)
    runtime = await async_client.post("/v1/date-invites/guest/response", headers={"X-Guest-Token": token}, json={})

    assert runtime.status_code == 422
    assert isinstance(runtime.json()["data"], list)
    assert isinstance(documented["data"], list)
    assert set(documented["data"][0]) <= set(runtime.json()["data"][0]) | {"input"}


@pytest.mark.parametrize("status", ["401", "422", "500", "503"])
async def test_openapi_shared_errors_given_status_will_declare_envelope_schema(
    async_client: AsyncClient,
    status: str,
) -> None:
    """共用錯誤回應要有可機器讀取的 ResponseSchema envelope 欄位契約。"""
    schema = (await async_client.get("/openapi.json")).json()
    content = schema["paths"]["/v1/finance/accounts/"]["get"]["responses"][status]["content"]["application/json"]
    ref = content["schema"]["$ref"].rsplit("/", 1)[-1]
    properties = schema["components"]["schemas"][ref]["properties"]

    assert {"result", "code", "message", "data"} <= set(properties)


@pytest.mark.parametrize(
    ("status", "expected_codes"),
    [
        ("401", {"AUTH_FAILED", "AUTH_TOKEN_EXPIRED"}),
        ("503", {"SYS_UNAVAILABLE", "SYS_REDIS_UNAVAILABLE"}),
        ("500", {"資料庫操作失敗", "未預期錯誤", "未預期錯誤（development）"}),
    ],
)
async def test_openapi_shared_errors_given_status_will_document_reachable_code_examples(
    async_client: AsyncClient,
    status: str,
    expected_codes: set[str],
) -> None:
    """examples 需涵蓋該狀態碼可達的父類／子類 code 與 development 500 變體。"""
    schema = (await async_client.get("/openapi.json")).json()
    examples = schema["paths"]["/v1/finance/accounts/"]["get"]["responses"][status]["content"]["application/json"][
        "examples"
    ]

    assert set(examples) == expected_codes


@pytest.mark.parametrize(("action", "method"), [("view", "get"), ("response", "post"), ("rsvp", "post")])
async def test_openapi_guest_errors_given_unavailable_host_or_module_will_document_exact_codes(
    async_client: AsyncClient,
    action: str,
    method: str,
) -> None:
    schema = (await async_client.get("/openapi.json")).json()
    responses = schema["paths"][f"/v1/date-invites/guest/{action}"][method]["responses"]
    host = responses["401"]["content"]["application/json"]["examples"]["Host 帳號停用"]["value"]
    unavailable = responses["503"]["content"]["application/json"]["examples"]

    assert host["code"] == "AUTH_FAILED"
    assert host["message"] == "帳號已被停用"
    # FastAPI 匯出 OpenAPI 時會移除 None；runtime 的 data=null 在文件範例中可能省略。
    assert host.get("data") is None
    assert host["result"] is False
    assert set(unavailable) == {"MODULE_UNAVAILABLE", "SYS_REDIS_UNAVAILABLE"}
    assert {example["value"]["code"] for example in unavailable.values()} == set(unavailable)
    expected_messages = {
        "MODULE_UNAVAILABLE": "此模組維護中，請稍後再試",
        "SYS_REDIS_UNAVAILABLE": "服務狀態暫時無法確認，請稍後再試",
    }
    for code, example in unavailable.items():
        assert {"data": None, **example["value"]} == {
            "result": False,
            "code": code,
            "message": expected_messages[code],
            "data": None,
        }


async def _create_guest_token(client: AsyncClient, factory: ApiUserFactory) -> str:
    credentials = await factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(client, credentials))
    base = "/v1/date-invites"
    location = await client.post(f"{base}/locations/", headers=headers, json={"name": "驗證契約地點"})
    assert location.status_code == 200, location.text
    start = now_utc() + timedelta(days=1)
    invite = await client.post(
        f"{base}/",
        headers=headers,
        json={
            "title": "驗證錯誤契約",
            "available_start_at": start.isoformat(),
            "available_end_at": (start + timedelta(days=5)).isoformat(),
            "expires_at": (start + timedelta(days=4)).isoformat(),
            "locations": [{"location_id": location.json()["data"]["id"]}],
        },
    )
    assert invite.status_code == 200, invite.text
    guest = await client.post(f"{base}/{invite.json()['data']['id']}/guests", headers=headers, json={})
    assert guest.status_code == 200, guest.text
    token = guest.json()["data"]["token"]
    assert isinstance(token, str)
    return token
