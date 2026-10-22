from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import BusinessError, NotFoundError

# =========================================
#  公開申請審核 (Note Publish Review)
# =========================================
LIST_PENDING_SUMMARY = "[Admin] 取得公開申請審核佇列"
LIST_PENDING_DESC = """
## 功能說明
取得全站 `visibility=pending` 的筆記列表（非 Admin 使用者申請公開、尚未審核），
依**筆記建立時間**由舊到新排序，支援分頁。
駁回後重新申請的筆記不會重新排到佇列尾端，而是依原本的建立時間排序。

## 回傳欄位
- **`user_id`**：申請者 user_id，供 Admin 對照使用者。
- **`content_preview`** / **`cover_image_url`**：與一般筆記列表相同的內容摘要。
"""
LIST_PENDING_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

GET_PENDING_SUMMARY = "[Admin] 取得待審筆記全文"
GET_PENDING_DESC = """
## 功能說明
審核前讀取單一 `visibility=pending` 筆記的完整內容與全部附件，避免只看列表摘要就核准或駁回。

## 限制
- 只回傳目前為 `pending` 的筆記；其他狀態（含他人私人筆記）一律回 404，Admin 不能藉此讀取私人筆記。
"""
GET_PENDING_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError, description="資源不存在", examples={"非待審": "找不到該筆記，或該筆記目前非審核中狀態"}
    ),
)

APPROVE_SUMMARY = "[Admin] 核准筆記公開申請"
APPROVE_DESC = """
## 功能說明
將 `visibility=pending` 的筆記核准為 `public`，全站可見。

## 限制
- 僅能對目前為 `pending` 狀態的筆記操作，否則回傳 400（`BusinessError`）。
"""
APPROVE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到筆記": "找不到該筆記"})
    | doc_from_exc(BusinessError, description="業務規則拒絕", examples={"非審核中": "此筆記目前非審核中狀態"}),
)

REJECT_SUMMARY = "[Admin] 駁回筆記公開申請"
REJECT_DESC = """
## 功能說明
將 `visibility=pending` 的筆記駁回為 `rejected`，不會公開。
系統不記錄駁回原因；如需通知使用者，請透過站外機制另行告知。

## 重新申請
使用者可自行將筆記 `visibility` 再次改為 `public`，會重新進入 `pending` 審核佇列。

## 限制
- 僅能對目前為 `pending` 狀態的筆記操作，否則回傳 400（`BusinessError`）。
"""
REJECT_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], APPROVE_RESPONSES)

# =========================================
#  已公開內容管理 (Public Note Moderation)
# =========================================
LIST_PUBLIC_SUMMARY = "[Admin] 瀏覽全站公開筆記"
LIST_PUBLIC_DESC = """
## 功能說明
取得全站 `visibility=public` 的筆記列表，供 Admin 尋找需要下架的內容；
支援關鍵字與標籤搜尋，搜尋參數與一般公開列表相同。

## 回傳欄位
- **`user_id`**：作者 user_id，供 Admin 對照使用者。
"""
LIST_PUBLIC_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

TAKEDOWN_SUMMARY = "[Admin] 下架已公開筆記"
TAKEDOWN_DESC = """
## 功能說明
將 `visibility=public` 的筆記直接改為 `private`，全站立即不可見。
用於內容違規時的即時下架，與審核流程的 `reject` 是獨立的兩個動作。

## 重新公開
使用者可自行將筆記 `visibility` 再次改為 `public`，會重新進入 `pending` 審核佇列（比照曾被駁回的筆記）。

## 限制
- 僅能對目前為 `public` 狀態的筆記操作，否則回傳 400（`BusinessError`）。
"""
TAKEDOWN_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到筆記": "找不到該筆記"})
    | doc_from_exc(BusinessError, description="業務規則拒絕", examples={"非公開狀態": "此筆記目前非公開狀態"}),
)
