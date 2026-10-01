from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.note._shared import BASE_RESPONSES
from app.core.exceptions.types import AccessDeniedError, NotFoundError

# =========================================
#  Search API
# =========================================
SEARCH_SUMMARY = "搜尋筆記列表"
SEARCH_DESC = """
## 功能說明
獲取使用者的個人筆記列表，支援分頁與關鍵字搜尋。

## 篩選參數說明
- **關鍵字** (`keyword`)：比對筆記的「標題」與「內容」（不含標籤）。
- **標籤** (`tag`)：精確比對單一標籤。
- **可見性** (`visibility`)：可篩選 `private` / `public` / `pending` / `rejected`；不帶則回傳本人全部筆記。
- **分頁機制**：預設每頁 20 筆 (`per_page`)。

## 回傳欄位
- **`visibility`**：每筆筆記的可見性；`pending` 表示申請公開審核中，`rejected` 表示已被 Admin 駁回。
- **`content_preview`**：內容純文字摘要（約 80 字），不含完整 Markdown。
- **`cover_image_url`**：內文第一張 Markdown 圖片 URL；無圖片時為 `null`。
- 列表**不含**完整 `content` 與 `images`；詳情請用 `GET /notes/{note_id}`。
"""
SEARCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Create API
# =========================================
CREATE_SUMMARY = "新增筆記 (支援圖片附件同步)"
CREATE_DESC = """
## 功能說明
建立一篇新筆記。

## 圖片附件同步
前端可將 `POST /files/upload` 回傳的本站圖片 URL 插入 `content`（Markdown 或 HTML）。
存檔時系統會掃描 `content` 內的 `/files/public/` 圖片 URL，
並同步 `note_file_attachments` 關聯（出現在回應的 `images` 陣列）。

- **僅筆記擁有者上傳的檔案**會建立附件關聯。
- 他人檔案 URL 可留在 Markdown 內文，但**不會**建立附件關聯，也**不會**因筆記操作而被刪除。
- 刪除筆記時**不會**刪除 `FileResource` 紀錄或磁碟檔案。

## 可見性 (`visibility`)
- **`private`**（預設）：僅本人可透過 API 讀寫。
- **`public`**：申請公開。一般使用者送出後會先變成 `pending`（審核中），
  待 Admin 於後台核准後才會轉為 `public`、被免登入的 `GET /notes/public/` 列表與詳情 API 讀取；
  Admin 帳號送出則略過審核直接生效。管理操作仍僅限本人。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Get API
# =========================================
GET_SUMMARY = "取得單一筆記"
GET_DESC = """
## 功能說明
透過 `note_id` 獲取完整筆記內容。
回傳資料中會包含一個 `images` 陣列，列出所有被這篇筆記參照到的實體圖片資源。

## 回傳欄位
- **`visibility`**：目前筆記的可見性設定。
"""
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到筆記": "找不到該筆記"})
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"無法查看": "無權查看此筆記"}),
)


# =========================================
#  Update API
# =========================================
UPDATE_SUMMARY = "修改筆記"
UPDATE_DESC = """
## 功能說明
更新筆記的標題、內容、標籤或可見性 (`visibility`)。
若 `content` 被修改，系統會重新同步 `note_file_attachments` 關聯（新增、移除、排序）；
**不會**刪除 `FileResource` 紀錄或磁碟檔案。僅筆記擁有者上傳的本站 URL 會納入附件。

## 可見性 (`visibility`)
- 可改為 `private` 或 `public`（`profile` 等進階選項尚未開放寫入）。
- 非 Admin 使用者送出 `public`：若筆記目前已是 `public`（例如僅編輯內容），維持 `public`、不會重新觸發審核；
  其餘情況（首次申請或曾被 Admin 駁回 `rejected`）一律先轉為 `pending`，需等待 Admin 核准。
- Admin 帳號送出 `public` 一律略過審核直接生效。

## 欄位省略與 null
- 省略的欄位不變更。
- `title`、`content`、`visibility` 送 `null` 回 `422`。
- `tags` 送 `null` 會清除標籤；送陣列則全量覆蓋。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], GET_RESPONSES)


# =========================================
#  Delete API
# =========================================
DELETE_SUMMARY = "刪除筆記"
DELETE_DESC = """
## 功能說明
筆記為軟刪除（設定 `deleted_at`，不會從資料庫實際移除）；系統會另外以應用層邏輯清除該筆記的
`note_file_attachments` 關聯列（非資料庫 cascade）。
**不會**刪除 `FileResource` 紀錄或磁碟上的實體檔案。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], GET_RESPONSES)
