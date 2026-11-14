"""外部呼叫的逾時、錯誤轉譯與安全紀錄。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import httpx
import pytest
from loguru import logger

from app.core.exceptions.types import ExternalServiceError, TurnstileUnavailableError, TurnstileVerificationError
from app.integrations._http import call_external

if TYPE_CHECKING:
    from loguru import Message

pytestmark = pytest.mark.unit


async def _operation() -> str:
    return "ok"


@pytest.fixture
def external_logs() -> Iterator[list[dict[str, object]]]:
    records: list[dict[str, object]] = []

    def capture(message: Message) -> None:
        records.append(dict(message.record["extra"]))

    sink = logger.add(capture)
    try:
        yield records
    finally:
        logger.remove(sink)


async def test_call_external_given_success_will_return_value_and_log_once(
    external_logs: list[dict[str, object]],
) -> None:
    call = AsyncMock(spec=_operation, return_value="ok")
    result = await call_external("vendor", "operation", call, timeout=1, unavailable=ExternalServiceError)

    assert result == "ok"
    call.assert_awaited_once_with()
    assert len(external_logs) == 1
    assert external_logs[0] == {
        "vendor": "vendor",
        "operation": "operation",
        "duration_ms": external_logs[0]["duration_ms"],
        "outcome": "success",
    }
    assert isinstance(external_logs[0]["duration_ms"], float)
    assert external_logs[0]["duration_ms"] >= 0


async def test_call_external_given_timeout_will_cancel_and_convert_error() -> None:
    cancelled = asyncio.Event()

    async def wait() -> str:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
        return "unreachable"

    call = AsyncMock(spec=_operation, side_effect=wait)
    with pytest.raises(TurnstileUnavailableError) as caught:
        await call_external("vendor", "operation", call, timeout=0.001, unavailable=TurnstileUnavailableError)

    assert isinstance(caught.value.__cause__, TimeoutError)
    assert cancelled.is_set()
    call.assert_awaited_once_with()


@pytest.mark.parametrize("error", [httpx.ConnectError("private payload"), OSError("private payload"), TimeoutError()])
async def test_call_external_given_transport_failure_will_chain_unavailable_error(error: Exception) -> None:
    call = AsyncMock(spec=_operation, side_effect=error)

    with pytest.raises(TurnstileUnavailableError) as caught:
        await call_external("vendor", "operation", call, timeout=1, unavailable=TurnstileUnavailableError)

    assert caught.value.__cause__ is error
    call.assert_awaited_once_with()


@pytest.mark.parametrize("error", [TurnstileVerificationError(), ExternalServiceError(), ValueError("unexpected")])
async def test_call_external_given_application_or_unexpected_error_will_propagate_original(error: Exception) -> None:
    call = AsyncMock(spec=_operation, side_effect=error)

    with pytest.raises(type(error)) as caught:
        await call_external("vendor", "operation", call, timeout=1, unavailable=TurnstileUnavailableError)

    assert caught.value is error
    call.assert_awaited_once_with()


async def test_call_external_given_cancellation_will_propagate_without_conversion(
    external_logs: list[dict[str, object]],
) -> None:
    error = asyncio.CancelledError()
    call = AsyncMock(spec=_operation, side_effect=error)

    with pytest.raises(asyncio.CancelledError) as caught:
        await call_external("vendor", "operation", call, timeout=1, unavailable=TurnstileUnavailableError)

    assert caught.value is error
    assert len(external_logs) == 1
    assert external_logs[0]["outcome"] == "cancelled"


async def test_call_external_given_http_status_failure_will_log_status_without_payload(
    external_logs: list[dict[str, object]],
) -> None:
    canary = "TOKEN_SECRET_EMAIL_IP_PAYLOAD"
    request = httpx.Request("POST", "https://vendor.example/" + canary, content=canary)
    response = httpx.Response(502, request=request, content=canary)
    error = httpx.HTTPStatusError(canary, request=request, response=response)
    call = AsyncMock(spec=_operation, side_effect=error)

    with pytest.raises(ExternalServiceError):
        await call_external("vendor", "operation", call, timeout=1, unavailable=ExternalServiceError)

    assert len(external_logs) == 1
    assert external_logs[0] == {
        "vendor": "vendor",
        "operation": "operation",
        "duration_ms": external_logs[0]["duration_ms"],
        "outcome": "failure",
        "exception_type": "HTTPStatusError",
        "upstream_status": 502,
    }
    assert canary not in str(external_logs)


async def test_call_external_given_threaded_sdk_call_will_return_result() -> None:
    result = await call_external(
        "sdk", "send", lambda: asyncio.to_thread(str, 123), timeout=1, unavailable=ExternalServiceError
    )
    assert result == "123"


async def test_call_external_given_business_rejection_will_log_rejected_at_info(
    external_logs: list[dict[str, object]],
) -> None:
    call = AsyncMock(spec=_operation, side_effect=ExternalServiceError(message="rejected by vendor"))
    with pytest.raises(ExternalServiceError):
        await call_external("vendor", "operation", call, timeout=1, unavailable=TurnstileUnavailableError)

    assert len(external_logs) == 1
    assert external_logs[0]["outcome"] == "rejected"
    assert external_logs[0]["exception_type"] == "ExternalServiceError"


async def test_call_external_given_client_raised_unavailable_will_log_failure(
    external_logs: list[dict[str, object]],
) -> None:
    call = AsyncMock(spec=_operation, side_effect=TurnstileUnavailableError())
    with pytest.raises(TurnstileUnavailableError):
        await call_external("vendor", "operation", call, timeout=1, unavailable=TurnstileUnavailableError)

    assert external_logs[0]["outcome"] == "failure"
