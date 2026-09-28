from __future__ import annotations

import pytest
from httpx import AsyncClient

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_BASE_ERRORS = frozenset({"401", "403", "422"})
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
    ("/v1/food-items/{food_id}", "patch", frozenset({"401", "403", "404", "409", "422"})),
    ("/v1/diet-logs/batch", "post", frozenset({"401", "403", "404", "422", "429"})),
    ("/v1/workout-logs/", "post", frozenset({"401", "403", "404", "409", "422", "429"})),
    ("/v1/workout-logs/{session_id}", "patch", frozenset({"400", "401", "403", "404", "422", "429"})),
    ("/v1/notes/{note_id}/comments/{comment_id}", "delete", frozenset({"401", "403", "404", "422", "429"})),
    ("/v1/admin/notes/pending/{note_id}", "get", _ITEM_ERRORS),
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
