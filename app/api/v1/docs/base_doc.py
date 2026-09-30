# app/api/v1/docs/base_doc.py
from collections.abc import Sequence
from typing import Any

from app.core.exceptions.base import AppExceptionError
from app.core.exceptions.types import (
    AccessDeniedError,
    AuthenticationError,
    ExternalServiceError,
    NotFoundError,
    RedisUnavailableError,
    ServiceUnavailableError,
    TokenExpiredError,
    TokenInvalidError,
    ValidationDocError,
)
from app.shared.base_schema import ResponseSchema


def doc_from_exc(
    exc_class: type[AppExceptionError],
    description: str | None = None,
    examples: dict[str, str] | None = None,  # 🔥 這裡補上 examples 參數
    variants: Sequence[type[AppExceptionError]] | None = None,
) -> dict[int, Any]:
    """
    自動化文件產生器：直接傳入 Exception 類別，自動解構並產出 Swagger 格式
    支援單一範例、多重情境範例 (examples)，或同狀態碼的多個子類 code (variants)
    所有回應都帶 ResponseSchema[Any] 作為機器可讀的 envelope schema
    """
    status_code = getattr(exc_class, "status_code", 400)
    code = getattr(exc_class, "code", "UNKNOWN_ERROR")
    default_message = getattr(exc_class, "message", "未知錯誤")

    if variants:
        return {
            status_code: {
                "description": description or default_message,
                "model": ResponseSchema[Any],
                "content": {
                    "application/json": {
                        "examples": {
                            v.code: {
                                "summary": v.code,
                                "value": {"result": False, "code": v.code, "message": v.message, "data": None},
                            }
                            for v in variants
                        }
                    }
                },
            }
        }

    # 💡 1. 如果有傳入 examples (多重情境展開)
    if examples:
        openapi_examples = {}
        for summary_name, msg in examples.items():
            openapi_examples[summary_name] = {
                "summary": summary_name,
                "value": {"result": False, "code": code, "message": msg, "data": None},
            }
        return {
            status_code: {
                "description": description or default_message,
                "model": ResponseSchema[Any],
                "content": {"application/json": {"examples": openapi_examples}},
            }
        }

    # 💡 2. 如果沒有傳入 examples (維持原本的單一範例)
    return {
        status_code: {
            "description": description or default_message,
            "model": ResponseSchema[Any],
            "content": {
                "application/json": {
                    "example": {"result": False, "code": code, "message": default_message, "data": None}
                }
            },
        }
    }


# 💡 預先生成全域常用的標準錯誤，供其他模組直接引用
AUTH_ERROR_401 = doc_from_exc(
    AuthenticationError,
    description="憑證已過期或無效 (認證失敗)",
    variants=[AuthenticationError, TokenExpiredError, TokenInvalidError],
)
PERMISSION_ERROR_403 = doc_from_exc(AccessDeniedError, description="權限不足 (禁止存取)")
NOT_FOUND_ERROR_404 = doc_from_exc(NotFoundError, description="找不到指定的資源")
VALIDATION_ERROR_422: dict[int, Any] = {
    422: {
        "description": "資料格式錯誤 (Validation Error)",
        "model": ResponseSchema[Any],
        "content": {
            "application/json": {
                "example": {
                    "result": False,
                    "code": ValidationDocError.code,
                    "message": "參數驗證失敗: name: Field required",
                    # runtime 的 data 是 FastAPI／Pydantic 的錯誤清單，不是 null
                    "data": [{"type": "missing", "loc": ["body", "name"], "msg": "Field required", "input": {}}],
                }
            }
        },
    }
}
EXTERNAL_SERVICE_ERROR_500 = doc_from_exc(ExternalServiceError, description="外部服務異常")

# 💡 通用 5xx：由 factory 在 api_router 層統一掛到所有 endpoint；endpoint 自行宣告的同狀態碼優先
SERVER_ERROR_500: dict[int, Any] = {
    500: {
        "description": "伺服器內部錯誤（資料庫操作失敗或未預期錯誤）",
        "model": ResponseSchema[Any],
        "content": {
            "application/json": {
                "examples": {
                    "資料庫操作失敗": {
                        "summary": "資料庫操作失敗",
                        "value": {"result": False, "code": "DB_ERROR", "message": "資料庫操作失敗", "data": None},
                    },
                    "未預期錯誤": {
                        "summary": "未預期錯誤",
                        "value": {
                            "result": False,
                            "code": "INTERNAL_SERVER_ERROR",
                            "message": "系統發生未預期錯誤，請聯繫管理員",
                            "data": None,
                        },
                    },
                    "未預期錯誤（development）": {
                        "summary": "未預期錯誤（development）",
                        "value": {
                            "result": False,
                            "code": "INTERNAL_SERVER_ERROR",
                            "message": "系統發生未預期錯誤，請聯繫管理員",
                            # development 模式 data 為 str(exc)（SQLAlchemyError 僅回型別名稱）；production 為 null
                            "data": "unexpected error detail",
                        },
                    },
                }
            }
        },
    }
}
SERVICE_UNAVAILABLE_503 = doc_from_exc(
    ServiceUnavailableError,
    description="依賴服務暫時無法使用（Redis、外部驗證服務等），請稍後重試",
    variants=[ServiceUnavailableError, RedisUnavailableError],
)
COMMON_SERVER_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {**SERVER_ERROR_500, **SERVICE_UNAVAILABLE_503}
