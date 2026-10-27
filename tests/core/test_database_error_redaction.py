"""Database／Sentry錯誤內容去敏回歸測試。"""

from typing import Any, cast
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import Request
from loguru import logger
from sentry_sdk.types import Event, Hint, Log
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.bootstrap import init_system_data
from app.core.exceptions import DatabaseError
from app.core.exceptions.handler import _global_exception_handler
from app.core.setup.monitoring import _before_send, _before_send_log, _init_sentry
from app.database.postgres import engine, execute_write, save_to_db
from app.features.finance.models.finance_category import FinanceCategory
from app.shared.base_repository import BaseRepository

_CANARY = "private-db-canary@example.com"


class _UniqueViolationError(Exception):
    constraint_name = "uq_users_email"


def _integrity_error() -> IntegrityError:
    return IntegrityError(
        "INSERT INTO users (email) VALUES (:email)",
        {"email": _CANARY},
        _UniqueViolationError("duplicate"),
    )


@pytest.mark.unit
def test_engine_given_sql_error_will_hide_sql_parameters_in_exception_strings() -> None:
    assert engine.sync_engine.hide_parameters is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_save_to_db_given_integrity_error_will_log_only_safe_context() -> None:
    session = AsyncMock(spec=AsyncSession)
    error = _integrity_error()
    session.flush = AsyncMock(side_effect=error)
    messages: list[str] = []

    def capture(message: object) -> None:
        messages.append(str(message))

    sink_id = logger.add(capture, format="{message} {extra}", level="ERROR")

    try:
        with pytest.raises(DatabaseError) as caught:
            await save_to_db(session, instances=[])
    finally:
        logger.remove(sink_id)

    output = "".join(messages)
    assert caught.value.__cause__ is error
    assert _CANARY not in output
    assert "uq_users_email" in output
    assert "IntegrityError" in output


@pytest.mark.unit
def test_sentry_before_send_given_integrity_error_will_remove_canary_and_locals() -> None:
    error = _integrity_error()
    raw = str(error)
    event = cast(
        Event,
        {
            "message": raw,
            "request": {"data": {"email": _CANARY}},
            "exception": {
                "values": [
                    {
                        "type": "IntegrityError",
                        "value": raw,
                        "stacktrace": {"frames": [{"filename": "repo.py", "vars": {"email": _CANARY}}]},
                    }
                ]
            },
        },
    )
    hint = cast(Hint, {"exc_info": (IntegrityError, error, None)})

    sanitized = _before_send(event, hint)

    assert _CANARY not in str(sanitized)
    assert sanitized.get("message") == "Database operation failed (details hidden)"
    exception = sanitized.get("exception")
    assert isinstance(exception, dict)
    values = exception.get("values")
    assert isinstance(values, list)
    stacktrace = values[0].get("stacktrace")
    assert isinstance(stacktrace, dict)
    frames = stacktrace.get("frames")
    assert isinstance(frames, list)
    assert "vars" not in frames[0]


@pytest.mark.unit
def test_sentry_before_send_log_given_db_detail_will_remove_body_and_parameters() -> None:
    raw = str(_integrity_error())
    log = cast(
        Log,
        {
            "severity_text": "ERROR",
            "severity_number": 17,
            "body": f"DB Flush Error: {raw}",
            "attributes": {
                "sentry.origin": "auto.log.loguru",
                "code.file.path": "app/database/postgres.py",
                "sentry.message.parameter.error": raw,
            },
            "time_unix_nano": 1,
            "trace_id": None,
            "span_id": None,
        },
    )

    sanitized = _before_send_log(log, cast(Hint, {}))

    assert _CANARY not in str(sanitized)
    assert sanitized["body"] == "Database operation failed (details hidden)"
    assert "sentry.message.parameter.error" not in sanitized["attributes"]


@pytest.mark.unit
def test_init_sentry_given_db_redaction_will_wire_db_redaction_hooks() -> None:
    with patch("app.core.setup.monitoring.sentry_sdk.init") as init:
        _init_sentry("production")

    kwargs = init.call_args.kwargs
    assert kwargs["before_send"] is _before_send
    assert kwargs["before_send_log"] is _before_send_log
    assert kwargs["include_local_variables"] is False
    assert kwargs["max_request_body_size"] == "never"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_global_handler_given_integrity_error_will_not_log_or_return_canary() -> None:
    request = Request(
        {
            "type": "http",
            "path": "/v1/private",
            "headers": [],
            "client": ("127.0.0.1", 50000),
            "method": "POST",
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )
    error = _integrity_error()
    messages: list[str] = []

    def capture(message: object) -> None:
        messages.append(str(message))

    sink_id = logger.add(capture, format="{message} {extra}", level="ERROR")
    try:
        with patch("app.core.exceptions.handler.sentry_sdk.capture_exception") as sentry_capture:
            response = await _global_exception_handler(request, error)
    finally:
        logger.remove(sink_id)

    assert _CANARY not in "".join(messages)
    assert _CANARY.encode() not in response.body
    sentry_capture.assert_called_once_with(error)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_bootstrap_given_failure_will_not_log_or_raise_raw_detail() -> None:
    session = AsyncMock(spec=AsyncSession)
    messages: list[str] = []

    def capture(message: object) -> None:
        messages.append(str(message))

    sink_id = logger.add(capture, format="{message} {extra}", level="CRITICAL")

    try:
        with (
            patch("app.core.bootstrap._init_roles", AsyncMock(side_effect=RuntimeError(_CANARY))),
            pytest.raises(DatabaseError) as caught,
        ):
            await init_system_data(session)
    finally:
        logger.remove(sink_id)

    assert _CANARY not in "".join(messages)
    assert _CANARY not in caught.value.message
    session.rollback.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_write_given_integrity_error_will_wrap_as_database_error_with_cause() -> None:
    """Core UPDATE／DELETE 的唯一鍵衝突要與 flush 一致地包成 DatabaseError，Service 才能轉成 409。"""
    session = AsyncMock(spec=AsyncSession)
    error = _integrity_error()
    session.execute = AsyncMock(side_effect=error)
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(str(message)), format="{message} {extra}", level="ERROR")

    try:
        with pytest.raises(DatabaseError) as caught:
            await execute_write(session, cast(Any, object()))
    finally:
        logger.remove(sink_id)

    assert caught.value.__cause__ is error
    assert _CANARY not in "".join(messages)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["update", "delete", "soft_delete"])
async def test_base_repository_given_unique_conflict_on_core_write_will_raise_database_error(operation: str) -> None:
    """BaseRepository 的 Core 寫入不可漏出原生 IntegrityError。"""
    session = AsyncMock(spec=AsyncSession)
    error = _integrity_error()
    session.execute = AsyncMock(side_effect=error)
    repo = BaseRepository(FinanceCategory, session)
    calls = {
        "update": lambda: repo.update(1, {"name": "x"}),
        "delete": lambda: repo.delete(1),
        "soft_delete": lambda: repo.soft_delete(1),
    }

    with pytest.raises(DatabaseError) as caught:
        await calls[operation]()

    assert isinstance(caught.value.__cause__, IntegrityError)
