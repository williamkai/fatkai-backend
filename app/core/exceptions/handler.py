from collections.abc import Sequence
from pathlib import Path
from traceback import extract_tb
from typing import Any

import sentry_sdk
from asyncpg.exceptions import DataError as AsyncpgDataError
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.config import settings
from app.core.exceptions.base import AppExceptionError
from app.shared.base_schema import ResponseSchema


def register_exception_handlers(app: FastAPI) -> None:
    """註冊全域例外處理器（實際 handler 邏輯見本檔下方 module-level private 函式）。"""
    app.add_exception_handler(AppExceptionError, _app_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)
    app.add_exception_handler(ValidationError, _pydantic_validation_exception_handler)
    app.add_exception_handler(DBAPIError, _db_api_exception_handler)
    app.add_exception_handler(Exception, _global_exception_handler)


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


def _is_integer_out_of_range(exc: BaseException) -> bool:
    """沿 __cause__／__context__ 鏈判斷是否為整數參數超出 PostgreSQL 型別範圍。

    asyncpg 在送出查詢前就拒絕超過 int32 的 ID，以 DataError（原因為 OverflowError）表示；
    這是使用者輸入問題，不是伺服器錯誤。
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, AsyncpgDataError) and isinstance(current.__cause__, OverflowError):
            return True
        current = current.__cause__ or current.__context__
    return False


def _integer_out_of_range_response(request: Request) -> JSONResponse:
    logger.warning(f"⚠️ [{request.method} {request.url.path}] 整數參數超出資料庫範圍")
    return _make_res(422, "VALIDATION_ERROR", "參數驗證失敗: 數值超出允許範圍")


async def _db_api_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """讀取路徑的原生 DBAPIError：整數溢位轉 422；其餘維持交給 ServerErrorMiddleware 處理（500）。

    以專屬類別註冊而非 Exception，這樣 422 回應不會再被重新拋出而記成伺服器錯誤。
    """
    if _is_integer_out_of_range(exc):
        return _integer_out_of_range_response(request)
    raise exc


async def _global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if _is_integer_out_of_range(exc):
        return _integer_out_of_range_response(request)
    sentry_sdk.capture_exception(exc)
    logger.bind(
        exception_type=type(exc).__name__,
        stack=_safe_traceback_locations(exc),
    ).error(f"未處理例外：{request.method} {request.url.path}")
    msg = "系統發生未預期錯誤，請聯繫管理員"
    data = _development_exception_detail(exc) if settings.MODE == "development" else None
    return _make_res(500, "INTERNAL_SERVER_ERROR", msg, data)


def _safe_traceback_locations(exc: Exception) -> str:
    """只保留檔名、行號與函式名稱，不記exception message或frame locals。"""
    frames = extract_tb(exc.__traceback__)[-8:]
    return " -> ".join(f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}" for frame in frames)


def _development_exception_detail(exc: Exception) -> str:
    if isinstance(exc, SQLAlchemyError):
        return f"{type(exc).__name__}（SQL details hidden）"
    return str(exc)


def _log_app_exception(request: Request, exc: AppExceptionError) -> None:
    """4xx 的 message 可能含使用者提交的自由文字（如重名的帳戶名稱），
    只記錄狀態碼與錯誤碼，避免進入 log／Sentry（L-075）；5xx 的 message 由伺服器端產生，保留供除錯。"""
    prefix = f"[{request.method} {request.url.path}] [{exc.code}]"
    if exc.status_code >= 500:
        logger.error(f"{prefix}: {exc.message}")
        return
    logger.warning(f"{prefix} status={exc.status_code}")


async def _app_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    # 透過 isinstance 讓 Pylance 100% 辨識出子類別屬性，免用 cast
    if isinstance(exc, AppExceptionError):
        if _is_integer_out_of_range(exc):
            return await _global_exception_handler(request, exc)
        _log_app_exception(request, exc)
        return _make_res(exc.status_code, exc.code, exc.message, exc.data)
    return await _global_exception_handler(request, exc)


async def _validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, RequestValidationError):
        return _validation_error_response(request, exc.errors(), "Validation Error")
    return await _global_exception_handler(request, exc)


async def _pydantic_validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, ValidationError):
        return _validation_error_response(request, exc.errors(), "Pydantic Validation Error")
    return await _global_exception_handler(request, exc)
