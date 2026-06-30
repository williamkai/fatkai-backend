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
- **關鍵字** (`keyword`)：將同時比對筆記的「標題」、「內容」與「標籤」。
- **分頁機制**：預設每頁 20 筆 (`per_page`)。

## 回傳欄位
- **`visibility`**：每筆筆記的可見性（`private` / `public` 等）。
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
CREATE_SUMMARY = "新增筆記 (支援圖片自動歸檔)"
CREATE_DESC = """
## 功能說明
建立一篇新筆記。

## 💡 圖片自動綁定機制 (Auto-Bind)
前端可直接將 `POST /files/upload` 回傳的圖片 URL 插入至 `content` 中 (無論是 Markdown 或 HTML 格式)。
系統會在存檔時，自動使用正則表達式 (Regex) 掃描 `content` 內的圖片網址，並將那些圖片的擁有權正式綁定給這篇筆記。
這樣當筆記被刪除時，相關的圖片也能被系統追蹤或一併清理。

## 可見性 (`visibility`)
- **`private`**（預設）：僅本人可透過 API 讀寫。
- **`public`**：標記為全站公開意圖（公開列表 API 尚未實作，目前仍僅本人可管理）。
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
若 `content` 被修改，系統會自動重新掃描圖片網址，並將新加入的圖片綁定至此筆記。

## 可見性 (`visibility`)
- 可改為 `private` 或 `public`（`profile` 等進階選項尚未開放寫入）。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], GET_RESPONSES)


# =========================================
#  Delete API
# =========================================
DELETE_SUMMARY = "刪除筆記"
DELETE_DESC = """
## 功能說明
徹底刪除筆記。
觸發資料庫 Cascade Delete 時，與此筆記關聯的 `FileResource` 紀錄也會連帶被刪除 (或可依需求設定為孤兒狀態交由排程清理)。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], GET_RESPONSES)
