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

_ERROR_CONTRACTS = (
    ("/v1/finance/accounts/", "get", _BASE_ERRORS),
    ("/v1/finance/accounts/", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}", "get", _ITEM_ERRORS),
    ("/v1/finance/accounts/{account_id}", "patch", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}", "delete", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}/partition", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}/close", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/accounts/{account_id}/reactivate", "post", _CONFLICT_WRITE_ERRORS),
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
    ("/v1/finance/budgets/", "post", _BUSINESS_WRITE_ERRORS),
    ("/v1/finance/budgets/summaries", "get", _BASE_ERRORS),
    ("/v1/finance/budgets/{budget_id}", "get", _ITEM_ERRORS),
    ("/v1/finance/budgets/{budget_id}/summary", "get", _ITEM_ERRORS),
    ("/v1/finance/budgets/{budget_id}", "patch", _BUSINESS_WRITE_ERRORS),
    ("/v1/finance/budgets/{budget_id}", "delete", _ITEM_ERRORS),
    ("/v1/finance/goals/", "get", _BASE_ERRORS),
    ("/v1/finance/goals/", "post", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/goals/{goal_id}", "get", _ITEM_ERRORS),
    ("/v1/finance/goals/{goal_id}", "patch", _CONFLICT_WRITE_ERRORS),
    ("/v1/finance/goals/{goal_id}", "delete", _ITEM_ERRORS),
    ("/v1/food-items/{food_id}", "patch", frozenset({"401", "403", "404", "409", "422"})),
    ("/v1/diet-logs/batch", "post", frozenset({"401", "403", "404", "422", "429"})),
    ("/v1/workout-logs/", "post", frozenset({"401", "403", "404", "422", "429"})),
    ("/v1/workout-logs/{session_id}", "patch", frozenset({"400", "401", "403", "404", "422", "429"})),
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

    assert set(responses).difference({"200"}) == expected
