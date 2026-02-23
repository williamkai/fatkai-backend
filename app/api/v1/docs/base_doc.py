# app/api/v1/docs/base_doc.py
from typing import Any, Type
from app.core.exceptions.base import AppExceptionError
from app.core.exceptions.types import (
    AccessDeniedError,
    AuthenticationError,
    NotFoundError,
    ValidationErrorDoc,
)


def doc_from_exc(
    exc_class: Type[AppExceptionError],
    description: str = None,
    examples: dict[str, str] = None  # 🔥 這裡補上 examples 參數
) -> dict[int, Any]:
    """
    自動化文件產生器：直接傳入 Exception 類別，自動解構並產出 Swagger 格式
    支援單一範例或多重情境範例 (examples)
    """
    status_code = getattr(exc_class, "status_code", 400)
    code = getattr(exc_class, "code", "UNKNOWN_ERROR")
    default_message = getattr(exc_class, "message", "未知錯誤")

    # 💡 1. 如果有傳入 examples (多重情境展開)
    if examples:
        openapi_examples = {}
        for summary_name, msg in examples.items():
            openapi_examples[summary_name] = {
                "summary": summary_name,
                "value": {
                    "result": False,
                    "code": code,
                    "message": msg,
                    "data": None
                }
            }
        return {
            status_code: {
                "description": description or default_message,
                "content": {
                    "application/json": {
                        "examples": openapi_examples
                    }
                }
            }
        }

    # 💡 2. 如果沒有傳入 examples (維持原本的單一範例)
    return {
        status_code: {
            "description": description or default_message,
            "content": {
                "application/json": {
                    "example": {
                        "result": False,
                        "code": code,
                        "message": default_message,
                        "data": None
                    }
                }
            }
        }
    }


# 💡 預先生成全域常用的標準錯誤，供其他模組直接引用
AUTH_ERROR_401 = doc_from_exc(AuthenticationError, description="憑證已過期或無效 (認證失敗)")
PERMISSION_ERROR_403 = doc_from_exc(AccessDeniedError, description="權限不足 (禁止存取)")
NOT_FOUND_ERROR_404 = doc_from_exc(NotFoundError, description="找不到指定的資源")
VALIDATION_ERROR_422 = doc_from_exc(ValidationErrorDoc, description="資料格式錯誤 (Validation Error)")