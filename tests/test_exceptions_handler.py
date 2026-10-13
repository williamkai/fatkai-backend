# tests/test_exceptions_handler.py
from datetime import date

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from loguru import logger
from pydantic import BaseModel, Field, model_validator

from app.core.exceptions.handler import register_exception_handlers
from app.core.exceptions.types import AccessDeniedError, ConflictError, ExternalServiceError
from app.shared.base_schema import ResponseSchema

pytestmark = pytest.mark.unit


class InputModel(BaseModel):
    x: int


class DateRangeQueryParams(BaseModel):
    """模擬 Depends() 注入的查詢參數 + model_validator（與 DietLogAnalyticsParams 相同路徑）。"""

    start_date: date = Field(...)
    end_date: date = Field(...)

    @model_validator(mode="after")
    def validate_date_range(self) -> DateRangeQueryParams:
        if self.end_date < self.start_date:
            raise ValueError("end_date 不可早於 start_date")
        span_days = (self.end_date - self.start_date).days + 1
        if span_days > 365:
            raise ValueError("查詢區間不可超過 365 個曆日")
        return self


def make_test_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError("boom")

    @app.get("/denied")
    async def denied() -> dict[str, str]:
        raise AccessDeniedError(message="權限不足：需要管理員權限")

    @app.get("/conflict")
    async def conflict() -> dict[str, str]:
        raise ConflictError(message="帳戶名稱「CANARY-私人名稱」已存在")

    @app.get("/external")
    async def external() -> dict[str, str]:
        raise ExternalServiceError(message="上游服務失敗 SERVER-DETAIL")

    @app.post("/validate")
    async def validate(payload: InputModel) -> ResponseSchema[int]:
        return ResponseSchema(data=payload.x)

    @app.get("/date-range")
    async def date_range(params: DateRangeQueryParams = Depends()) -> ResponseSchema[str]:
        return ResponseSchema(data=f"{params.start_date}:{params.end_date}")

    return app


def test_app_exception_handler_given_app_error_will_return_contract() -> None:
    app = make_test_app()
    client = TestClient(app)

    resp = client.get("/denied")
    assert resp.status_code == 403

    body = resp.json()
    assert body["result"] is False
    assert body["code"] == AccessDeniedError.code
    assert body["message"] == "權限不足：需要管理員權限"


def test_request_validation_given_invalid_input_will_return_contract() -> None:
    app = make_test_app()
    client = TestClient(app)

    # 缺少必填欄位 x => 觸發 RequestValidationError
    resp = client.post("/validate", json={})
    assert resp.status_code == 422

    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "VALIDATION_ERROR"
    assert "參數驗證失敗" in body["message"]
    assert isinstance(body["data"], list)


def test_pydantic_validation_given_invalid_dependency_will_return_contract() -> None:
    app = make_test_app()
    client = TestClient(app, raise_server_exceptions=False)

    resp = client.get(
        "/date-range",
        params={"start_date": "2025-01-31", "end_date": "2026-05-15"},
    )
    assert resp.status_code == 422

    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "VALIDATION_ERROR"
    assert "參數驗證失敗" in body["message"]
    assert "查詢區間不可超過 365 個曆日" in body["message"]
    assert isinstance(body["data"], list)


def test_global_exception_handler_given_unexpected_error_will_return_contract() -> None:
    app = make_test_app()
    # 允許 500 例外由我們註冊的 exception handler 回傳，而不是在 TestClient 端重新拋出
    client = TestClient(app, raise_server_exceptions=False)

    resp = client.get("/boom")
    assert resp.status_code == 500

    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "INTERNAL_SERVER_ERROR"


def test_app_exception_handler_given_4xx_will_return_message_but_not_log_it() -> None:
    """L-075：4xx 的 message 可能含使用者輸入，response 保持契約，log 只記錄狀態碼與錯誤碼。"""
    records: list[str] = []
    sink_id = logger.add(lambda message: records.append(str(message)), level="WARNING")
    try:
        resp = TestClient(make_test_app()).get("/conflict")
    finally:
        logger.remove(sink_id)

    assert resp.status_code == 409
    assert "CANARY-私人名稱" in resp.json()["message"]
    assert records
    assert all("CANARY-私人名稱" not in record for record in records)
    assert any("/conflict" in record and "409" in record for record in records)


def test_app_exception_handler_given_5xx_will_keep_server_message_in_log() -> None:
    records: list[str] = []
    sink_id = logger.add(lambda message: records.append(str(message)), level="ERROR")
    try:
        TestClient(make_test_app()).get("/external")
    finally:
        logger.remove(sink_id)

    assert any("SERVER-DETAIL" in record for record in records)
