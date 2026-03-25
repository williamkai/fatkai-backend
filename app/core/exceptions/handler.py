# app/core/exceptions/handler.py
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger

from app.core.config import settings
from app.core.exceptions.base import AppExceptionError
from app.schemas.response import ResponseSchema


def register_exception_handlers(app: FastAPI) -> None:

    # 💡 統一回應工廠，減少重複程式碼
    def _make_res(status: int, code: str, msg: str, data: Any = None) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content=ResponseSchema[Any](result=False, code=code, message=msg, data=data).model_dump(),
        )

    @app.exception_handler(AppExceptionError)
    async def app_exception_handler(request: Request, exc: AppExceptionError) -> JSONResponse:
        # 根據狀態碼決定 Log 等級
        level = "ERROR" if exc.status_code >= 500 else "WARNING"
        logger.log(level, f"[{exc.code}]: {exc.message}")
        return _make_res(exc.status_code, exc.code, exc.message, exc.data)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        # 簡化驗證錯誤訊息提取
        error_msg = "; ".join([f"{e['loc'][-1]}: {e['msg']}" for e in exc.errors()])
        logger.warning(f"⚠️ Validation Error: {error_msg}")
        return _make_res(422, "VALIDATION_ERROR", f"參數驗證失敗: {error_msg}", exc.errors())

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(f"☠️ Unhandled Exception: {exc}")
        msg = "系統發生未預期錯誤，請聯繫管理員"
        # 開發模式下才回傳具體 Python 報錯資訊
        data = str(exc) if settings.MODE == "development" else None
        return _make_res(500, "INTERNAL_SERVER_ERROR", msg, data)
