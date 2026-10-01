"""本地 SQL 除錯：方案 B 每請求查詢次數摘要。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from fastapi import Request
from loguru import logger
from sqlalchemy import event
from sqlalchemy.engine import Connection, ExecutionContext
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import Session, SessionTransaction
from starlette.responses import Response

from app.core.config import settings

# 使用可變 list，讓 asyncio 與 SQLAlchemy greenlet 共用同一計數物件
_sql_query_count: ContextVar[list[int] | None] = ContextVar("sql_query_count", default=None)

_SESSION_HOLDER_KEY = "sql_count_holder"
_CONNECTION_HOLDER_KEY = "sql_count_holder"


class _ListenerState:
    registered: bool = False
    engine: AsyncEngine | None = None


def is_sql_debug_enabled() -> bool:
    return settings.MODE == "development" and settings.DEBUG_SQL


def reset_sql_query_count() -> None:
    """方案 B：每個 HTTP 請求開始前重置計數。"""
    _sql_query_count.set([0])


def get_sql_query_count() -> int:
    """方案 B：取得目前請求週期內的 SQL 執行次數。"""
    holder = _sql_query_count.get()
    return holder[0] if holder is not None else 0


def bind_sql_count_to_session(session: AsyncSession) -> None:
    """將目前請求的計數 holder 綁至 session，供 cursor 事件在 greenlet 內累加。"""
    if not is_sql_debug_enabled():
        return
    holder = _sql_query_count.get()
    if holder is not None:
        session.info[_SESSION_HOLDER_KEY] = holder


def _resolve_count_holder(conn: Connection, context: ExecutionContext | None) -> list[int] | None:
    """從 connection 或 execution context 的 session 取得計數 holder。"""
    holder = conn.info.get(_CONNECTION_HOLDER_KEY)
    if holder is not None:
        return holder

    if context is None:
        return _sql_query_count.get()

    session = getattr(context, "session", None)
    if session is not None:
        holder = session.info.get(_SESSION_HOLDER_KEY)
        if holder is not None:
            conn.info[_CONNECTION_HOLDER_KEY] = holder
            return holder

    return _sql_query_count.get()


def _increment_sql_query_count(conn: Connection, context: ExecutionContext | None) -> None:
    holder = _resolve_count_holder(conn, context)
    if holder is not None:
        holder[0] += 1


def _count_sql(
    conn: Connection,
    _cursor: object,
    _statement: str,
    _parameters: object,
    context: ExecutionContext,
    _executemany: bool,
) -> None:
    _increment_sql_query_count(conn, context)


def _bind_holder_to_connection(
    session: Session,
    _transaction: SessionTransaction,
    connection: Connection,
) -> None:
    holder = session.info.get(_SESSION_HOLDER_KEY)
    if holder is None:
        # pool 會重用 connection；未綁 holder 的 Session 必須清掉前一請求殘留，改由目前 ContextVar 計數
        connection.info.pop(_CONNECTION_HOLDER_KEY, None)
        return
    connection.info[_CONNECTION_HOLDER_KEY] = holder


def register_sql_debug_listeners(engine: AsyncEngine) -> None:
    """在 engine 上註冊 cursor / session 事件（僅 DEBUG_SQL 時呼叫一次）。"""
    if _ListenerState.registered or not is_sql_debug_enabled():
        return

    event.listen(engine.sync_engine, "before_cursor_execute", _count_sql)
    event.listen(Session, "after_begin", _bind_holder_to_connection)
    _ListenerState.registered = True
    _ListenerState.engine = engine


def _unregister_sql_debug_listeners(engine: AsyncEngine) -> None:
    """解除測試期間註冊的 listener，避免跨案例共享 process state。"""
    if not _ListenerState.registered or _ListenerState.engine is not engine:
        return
    event.remove(engine.sync_engine, "before_cursor_execute", _count_sql)
    event.remove(Session, "after_begin", _bind_holder_to_connection)
    _ListenerState.registered = False
    _ListenerState.engine = None


async def sql_query_count_middleware(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    reset_sql_query_count()
    response = await call_next(request)
    count = get_sql_query_count()
    logger.info(f"[SQL] {request.method} {request.url.path} → {count} queries")
    return response
