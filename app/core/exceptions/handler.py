from collections.abc import Sequence
from typing import Any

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

    def _validation_error_response(request: Request, errors: Sequence[Any], log_label: str) -> JSONResponse:
        error_msg = "; ".join([f"{_format_validation_loc(e['loc'])}: {e['msg']}" for e in errors])
        logger.warning(f"⚠️ [{request.method} {request.url.path}] {log_label}: {error_msg}")
        return _make_res(
            422,
            "VALIDATION_ERROR",
            f"參數驗證失敗: {error_msg}",
            jsonable_encoder(errors),
        )

    # ==========================================
    # 1. 定義所有 Handler 邏輯 (不使用裝飾器)
    # ==========================================

    async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(f"☠️ Unhandled Exception at [{request.method} {request.url.path}]: {exc}")
        msg = "系統發生未預期錯誤，請聯繫管理員"
        data = str(exc) if settings.MODE == "development" else None
        return _make_res(500, "INTERNAL_SERVER_ERROR", msg, data)

    async def app_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # 透過 isinstance 讓 Pylance 100% 辨識出子類別屬性，免用 cast
        if isinstance(exc, AppExceptionError):
            level = "ERROR" if exc.status_code >= 500 else "WARNING"
            logger.log(level, f"[{request.method} {request.url.path}] [{exc.code}]: {exc.message}")
            return _make_res(exc.status_code, exc.code, exc.message, exc.data)
        return await global_exception_handler(request, exc)

    async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, RequestValidationError):
            return _validation_error_response(request, exc.errors(), "Validation Error")
        return await global_exception_handler(request, exc)

    async def pydantic_validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, ValidationError):
            return _validation_error_response(request, exc.errors(), "Pydantic Validation Error")
        return await global_exception_handler(request, exc)

    # ==========================================
    # 2. 顯式註冊 (此時型別完美契合，完全不需要 cast)
    # ==========================================
    app.add_exception_handler(AppExceptionError, app_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(ValidationError, pydantic_validation_exception_handler)
    app.add_exception_handler(Exception, global_exception_handler)
