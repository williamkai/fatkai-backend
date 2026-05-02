# tests/test_exceptions_handler.py
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.exceptions.handler import register_exception_handlers
from app.core.exceptions.types import AccessDeniedError
from app.shared.base_schema import ResponseSchema


class InputModel(BaseModel):
    x: int


def make_test_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError("boom")

    @app.get("/denied")
    async def denied() -> dict[str, str]:
        raise AccessDeniedError(message="權限不足：需要管理員權限")

    @app.post("/validate")
    async def validate(payload: InputModel) -> ResponseSchema[int]:
        return ResponseSchema(data=payload.x)

    return app


def test_app_exception_handler_returns_contract() -> None:
    app = make_test_app()
    client = TestClient(app)

    resp = client.get("/denied")
    assert resp.status_code == 403

    body = resp.json()
    assert body["result"] is False
    assert body["code"] == AccessDeniedError.code
    assert body["message"] == "權限不足：需要管理員權限"


def test_request_validation_error_returns_contract() -> None:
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


def test_global_exception_handler_returns_contract() -> None:
    app = make_test_app()
    # 允許 500 例外由我們註冊的 exception handler 回傳，而不是在 TestClient 端重新拋出
    client = TestClient(app, raise_server_exceptions=False)

    resp = client.get("/boom")
    assert resp.status_code == 500

    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "INTERNAL_SERVER_ERROR"
