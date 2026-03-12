from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger

from app.core.config import settings
from app.core.exceptions.base import AppExceptionError
from app.schemas.response import ResponseSchema


def register_exception_handlers(app: FastAPI):

    @app.exception_handler(AppExceptionError)
    async def app_exception_handler(request: Request, exc: AppExceptionError):
        log_method = logger.error if exc.status_code >= 500 else logger.warning
        log_method(f"[{exc.code}]: {exc.message}")

        return JSONResponse(
            status_code=exc.status_code,
            content=ResponseSchema(
                result=False,
                code=exc.code,
                message=exc.message,
                data=exc.data,
            ).model_dump(),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        error_msg = "; ".join([f"{e['loc'][-1]}: {e['msg']}" for e in exc.errors()])
        logger.warning(f"⚠️ Validation Error: {error_msg}")

        return JSONResponse(
            status_code=422,
            content=ResponseSchema(
                result=False,
                code="VALIDATION_ERROR",
                message=f"參數驗證失敗: {error_msg}",
                data=exc.errors(),
            ).model_dump(),
        )

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.exception(f"☠️ Unhandled Exception: {exc}")
        return JSONResponse(
            status_code=500,
            content=ResponseSchema(
                result=False,
                code="INTERNAL_SERVER_ERROR",
                message="系統發生未預期錯誤，請聯繫管理員",
                data=str(exc) if settings.MODE == "development" else None,
            ).model_dump(),
        )
