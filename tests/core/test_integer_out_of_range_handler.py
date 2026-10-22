"""整數參數超出 int32 範圍屬使用者輸入問題：全域處理器應回 422，而非 500 並送 Sentry。"""

import json

import pytest
from asyncpg.exceptions import DataError as AsyncpgDataError
from sqlalchemy.exc import DBAPIError
from starlette.requests import Request

from app.core.exceptions import DatabaseError
from app.core.exceptions.handler import (
    _app_exception_handler,
    _db_api_exception_handler,
    _global_exception_handler,
    _is_integer_out_of_range,
)

pytestmark = pytest.mark.unit


def _overflow_error() -> AsyncpgDataError:
    data_error = AsyncpgDataError("invalid input for query argument $1: 99999999999 (value out of int32 range)")
    data_error.__cause__ = OverflowError("value out of int32 range")
    return data_error


def _request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/v1/foods/99999999999", "headers": []})


def test_is_integer_out_of_range_given_overflow_chain_will_return_true() -> None:
    wrapped = RuntimeError("wrapper")
    wrapped.__cause__ = _overflow_error()

    assert _is_integer_out_of_range(wrapped) is True


def test_is_integer_out_of_range_given_other_data_error_will_return_false() -> None:
    assert _is_integer_out_of_range(AsyncpgDataError("invalid input for query argument")) is False
    assert _is_integer_out_of_range(RuntimeError("boom")) is False


@pytest.mark.asyncio
async def test_global_handler_given_overflow_will_return_422_without_sentry(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[BaseException] = []
    monkeypatch.setattr("app.core.exceptions.handler.sentry_sdk.capture_exception", captured.append)

    response = await _global_exception_handler(_request(), _overflow_error())

    assert response.status_code == 422
    assert json.loads(bytes(response.body))["code"] == "VALIDATION_ERROR"
    assert captured == []


@pytest.mark.asyncio
async def test_app_handler_given_database_error_wrapping_overflow_will_return_422() -> None:
    error = DatabaseError()
    error.__cause__ = _overflow_error()

    response = await _app_exception_handler(_request(), error)

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_app_handler_given_plain_database_error_will_keep_500() -> None:
    response = await _app_exception_handler(_request(), DatabaseError())

    assert response.status_code == 500


@pytest.mark.asyncio
async def test_db_api_handler_given_overflow_will_return_422() -> None:
    response = await _db_api_exception_handler(_request(), _wrap_dbapi(_overflow_error()))

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_db_api_handler_given_other_db_error_will_reraise() -> None:
    error = _wrap_dbapi(AsyncpgDataError("invalid input"))

    with pytest.raises(DBAPIError):
        await _db_api_exception_handler(_request(), error)


def _wrap_dbapi(cause: BaseException) -> DBAPIError:
    error = DBAPIError("SELECT 1", None, cause)
    error.__cause__ = cause
    return error
