"""本地 SQL 除錯：方案 B 每請求查詢次數摘要。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from fastapi import Request
from loguru import logger
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.responses import Response

from app.core.config import settings

_sql_query_count: ContextVar[int] = ContextVar("sql_query_count", default=0)


class _ListenerState:
    registered: bool = False


def is_sql_debug_enabled() -> bool:
    return settings.MODE == "development" and settings.DEBUG_SQL


def reset_sql_query_count() -> None:
    """方案 B：每個 HTTP 請求開始前重置計數。"""
    _sql_query_count.set(0)


def get_sql_query_count() -> int:
    """方案 B：取得目前請求週期內的 SQL 執行次數。"""
    return _sql_query_count.get()


def _increment_sql_query_count() -> None:
    _sql_query_count.set(_sql_query_count.get() + 1)


def register_sql_debug_listeners(engine: AsyncEngine) -> None:
    """在 engine 上註冊 before_cursor_execute 計數（僅 DEBUG_SQL 時呼叫一次）。"""
    if _ListenerState.registered or not is_sql_debug_enabled():
        return

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _count_sql(_conn, _cursor, _statement, _parameters, _context, _executemany) -> None:
        _increment_sql_query_count()

    _ListenerState.registered = True


async def sql_query_count_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    reset_sql_query_count()
    response = await call_next(request)
    count = get_sql_query_count()
    logger.info(f"[SQL] {request.method} {request.url.path} → {count} queries")
    return response
