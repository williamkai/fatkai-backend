# app/core/exceptions/handler.py
from collections.abc import Sequence
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions.base import AppExceptionError
from app.shared.base_schema import ResponseSchema


def register_exception_handlers(app: FastAPI) -> None:

    # 💡 統一回應工廠，減少重複程式碼
    def _make_res(status: int, code: str, msg: str, data: Any = None) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content=ResponseSchema[Any](result=False, code=code, message=msg, data=data).model_dump(),
        )

    def _format_validation_loc(loc: tuple[Any, ...] | list[Any]) -> str:
        if not loc:
            return "參數"
        return str(loc[-1])

    def _validation_error_response(errors: Sequence[Any], log_label: str) -> JSONResponse:
        error_msg = "; ".join([f"{_format_validation_loc(e['loc'])}: {e['msg']}" for e in errors])
        logger.warning(f"⚠️ {log_label}: {error_msg}")
        return _make_res(
            422,
            "VALIDATION_ERROR",
            f"參數驗證失敗: {error_msg}",
            jsonable_encoder(errors),
        )

    # ==========================================
    # 1. 定義所有 Handler 邏輯 (不使用裝飾器)
    # ==========================================

    async def app_exception_handler(request: Request, exc: AppExceptionError) -> JSONResponse:
        # 根據狀態碼決定 Log 等級（RateLimitError 429 走 WARNING）
        level = "ERROR" if exc.status_code >= 500 else "WARNING"
        logger.log(level, f"[{exc.code}]: {exc.message}")
        return _make_res(exc.status_code, exc.code, exc.message, exc.data)

    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _validation_error_response(exc.errors(), "Validation Error")

    async def pydantic_validation_exception_handler(request: Request, exc: ValidationError) -> JSONResponse:
        return _validation_error_response(exc.errors(), "Pydantic Validation Error")

    async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(f"☠️ Unhandled Exception: {exc}")
        msg = "系統發生未預期錯誤，請聯繫管理員"
        data = str(exc) if settings.MODE == "development" else None
        return _make_res(500, "INTERNAL_SERVER_ERROR", msg, data)

    # ==========================================
    # 2. 統一顯式註冊至 FastAPI App
    # ==========================================
    app.add_exception_handler(AppExceptionError, cast(Any, app_exception_handler))
    app.add_exception_handler(RequestValidationError, cast(Any, validation_exception_handler))
    app.add_exception_handler(ValidationError, cast(Any, pydantic_validation_exception_handler))
    app.add_exception_handler(Exception, cast(Any, global_exception_handler))
