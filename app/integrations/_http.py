"""外部呼叫共用的逾時、耗時紀錄與傳輸錯誤轉譯。"""

import asyncio
from collections.abc import Awaitable, Callable
from time import perf_counter

import httpx
from loguru import logger

from app.core.exceptions.base import AppExceptionError


async def call_external[T](
    vendor: str,
    operation: str,
    call: Callable[[], Awaitable[T]],
    *,
    timeout: float,
    unavailable: type[AppExceptionError],
) -> T:
    """執行一次外部呼叫；不重試，也不記錄傳輸內容或例外訊息。

    outcome 的 rejected 代表外部服務正常回應、但 client 將結果轉成業務錯誤（例如人機驗證未通過），
    與傳輸失敗的 failure 分開，避免正常的拒絕被算進外部服務故障。
    """
    started = perf_counter()
    outcome = "cancelled"
    details: dict[str, str | int] = {"exception_type": "CancelledError"}
    try:
        async with asyncio.timeout(timeout):
            result = await call()
        outcome, details = "success", {}
        return result
    except AppExceptionError as error:
        outcome = "failure" if isinstance(error, unavailable) else "rejected"
        details = {"exception_type": type(error).__name__}
        raise
    except Exception as error:
        outcome = "failure"
        details = {"exception_type": type(error).__name__}
        if isinstance(error, httpx.HTTPStatusError):
            details["upstream_status"] = error.response.status_code
        if isinstance(error, (httpx.HTTPError, TimeoutError, OSError)):
            raise unavailable() from error
        raise
    finally:
        logger.bind(
            vendor=vendor,
            operation=operation,
            duration_ms=(perf_counter() - started) * 1000,
            outcome=outcome,
            **details,
        ).log("INFO" if outcome in {"success", "rejected"} else "WARNING", "外部服務呼叫")
