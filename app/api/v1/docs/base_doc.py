# app/api/v1/docs/base_doc.py
from typing import Any


def make_error_response(status_code: int, message: str, description: str = None) -> dict[str, Any]:
    """
    快速產生 Swagger 的錯誤回應範例
    """
    return {
        "description": description or message,
        "content": {
            "application/json": {
                "example": {
                    "code": status_code,
                    "message": message,
                    "data": None
                }
            }
        }
    }

# 定義一些常用的標準錯誤，之後可以直接 import 使用
# 401 錯誤範例
AUTH_ERROR_401 = {401: make_error_response(401, "憑證已過期或無效", "認證失敗")}
# 403 錯誤範例
PERMISSION_ERROR_403 = {403: make_error_response(403, "權限不足", "禁止存取")}
# 404 錯誤範例
NOT_FOUND_ERROR_404 = {404: make_error_response(404, "找不到資源", "資源不存在")}
