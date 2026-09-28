from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import NotFoundError, RateLimitError

# =========================================
#  Public List API
# =========================================
PUBLIC_LIST_SUMMARY = "公開筆記列表（免登入）"
PUBLIC_LIST_DESC = """
## 功能說明
取得所有 `visibility=public` 的筆記，支援關鍵字搜尋與分頁。

## 權限
- **免登入**，不要求 NOTE 模組權限。

## 篩選參數
- **keyword**：比對標題與內容（不含標籤），最多 200 字元。
- **tag**：精確比對單一標籤。
- **page** / **per_page**：分頁，預設每頁 20 筆。

## 回傳欄位
- **`content_preview`**：從內文前 16,384 字元線性解析的純文字摘要（約 80 字）。
- **`cover_image_url`**：內文前 16,384 字元內第一張 Markdown 圖片 URL。
- **`author_nickname`**：作者 profile 暱稱。
- 列表**不含**完整 `content` 與 `images`；詳情請用 `GET /notes/public/{note_id}`。
"""
PUBLIC_LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422 | doc_from_exc(RateLimitError, description="公開筆記讀取次數超過限制"),
)


# =========================================
#  Public Get API
# =========================================
PUBLIC_GET_SUMMARY = "取得單一公開筆記（免登入）"
PUBLIC_GET_DESC = """
## 功能說明
透過 `note_id` 取得公開筆記完整內容。

## 權限
- **免登入**；僅當筆記為 `visibility=public` 時回傳，否則視為不存在（404）。
"""
PUBLIC_GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到筆記": "找不到該筆記"})
    | doc_from_exc(RateLimitError, description="公開筆記讀取次數超過限制"),
)
