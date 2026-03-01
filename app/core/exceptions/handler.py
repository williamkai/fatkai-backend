from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger

from app.core.config import settings
from app.core.exceptions.base import AppExceptionError
from app.schemas.response import ResponseSchema


def register_exception_handlers(app: FastAPI):
    # 1. 攔截我們自定義的 AppExceptionError
    @app.exception_handler(AppExceptionError)
    async def app_exception_handler(request: Request, exc: AppExceptionError):
        # 根據狀態碼決定 Log 層級
        log_method = logger.error if exc.status_code >= 500 else logger.warning
        log_method(f"[{exc.code}]: {exc.message}")

        return JSONResponse(
            status_code=exc.status_code,
            content=ResponseSchema(
                result=False,
                code=exc.code,  # 這裡看你要回傳 HTTP code 還是自定義 string code
                message=exc.message,
                data=exc.data,
            ).model_dump(),
        )

    # 2. 攔截 FastAPI 原生的驗證錯誤 (Pydantic)
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        error_msg = "; ".join([f"{e['loc'][-1]}: {e['msg']}" for e in exc.errors()])
        logger.warning(f"⚠️ Validation Error: {error_msg}")

        return JSONResponse(
            status_code=422,
            content=ResponseSchema(
                result=False,
                code="VALIDATION_ERROR",  # 🔥 修正：給一個明確的字串 Code
                message=f"參數驗證失敗: {error_msg}",
                data=exc.errors(),  # 把詳細錯誤放在 data 裡，方便 Debug
            ).model_dump(),
        )

    # 3. 攔截未知的 500 錯誤
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.exception(f"☠️ Unhandled Exception: {exc}")
        return JSONResponse(
            status_code=500,
            content=ResponseSchema(
                result=False,
                code="INTERNAL_SERVER_ERROR",
                message="系統發生未預期錯誤，請聯繫管理員",
                data=str(exc) if settings.MODE == "development" else None,  # 生產環境建議設為 None
            ).model_dump(),
        )
