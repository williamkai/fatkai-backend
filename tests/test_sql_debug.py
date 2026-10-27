"""SQL 除錯（方案 A + B）單元測試。"""

from __future__ import annotations

import pytest
from fastapi import Request
from loguru import logger
from starlette.responses import Response

from app.core.setup.sql_debug import (
    _sql_query_count,
    get_sql_query_count,
    is_sql_debug_enabled,
    reset_sql_query_count,
    sql_query_count_middleware,
)

pytestmark = pytest.mark.unit


def test_sql_query_count_given_reset_will_read_zero_then_value() -> None:
    reset_sql_query_count()
    assert get_sql_query_count() == 0


@pytest.mark.asyncio
async def test_sql_query_count_middleware_given_request_will_log_summary() -> None:
    reset_sql_query_count()

    async def call_next(_request: Request) -> Response:
        # 模擬 greenlet 內累加（與 before_cursor_execute 相同 holder 突變路徑）
        holder = _sql_query_count.get()
        if holder is not None:
            holder[0] += 2
        return Response(content="ok", status_code=200)

    request = Request({"type": "http", "method": "GET", "path": "/v1/finance/transactions", "headers": []})

    with logger.contextualize(), logger.catch():
        messages: list[str] = []

        def sink(message: str) -> None:
            messages.append(message)

        handler_id = logger.add(sink, format="{message}")
        try:
            response = await sql_query_count_middleware(request, call_next)
        finally:
            logger.remove(handler_id)

    assert response.status_code == 200
    assert any("[SQL] GET /v1/finance/transactions → 2 queries" in m for m in messages)


def test_is_sql_debug_enabled_given_development_and_flag_will_require_both(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "MODE", "development")
    monkeypatch.setattr(settings, "DEBUG_SQL", True)
    assert is_sql_debug_enabled() is True

    monkeypatch.setattr(settings, "DEBUG_SQL", False)
    assert is_sql_debug_enabled() is False

    monkeypatch.setattr(settings, "MODE", "production")
    monkeypatch.setattr(settings, "DEBUG_SQL", True)
    assert is_sql_debug_enabled() is False
