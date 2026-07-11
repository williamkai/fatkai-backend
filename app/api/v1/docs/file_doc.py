# app/api/v1/docs/file_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import BusinessError, NotFoundError

# =========================================
#  Upload API (上傳檔案)
# =========================================
UPLOAD_SUMMARY = "上傳圖片檔案"
UPLOAD_DESC = """
## 功能說明
上傳圖片並將其保存至伺服器。支援 JPG, PNG, GIF, WEBP 格式。
成功上傳後，將回傳一組對外的公開 `url`。

## 💡 使用情境
前端編輯器（如 Markdown 或富文本）攔截圖片上傳事件，呼叫此 API 後，
將拿到的 `url` 直接插入至編輯器內容中，例如：`![圖片標題](回傳的URL)`。

## 參數限制
- 檔案必須為圖片格式。
- `resource_type` 用於標記此圖片關聯的業務模組 (例如: `note`, `exercise`, `food`)。

## 模組權限
- 須持有 **FILES** 模組（管理員免檢）。
- 筆記貼圖為跨模組依賴：寫筆記要 NOTE，上傳圖片要 FILES；由前端揭露，不在此 endpoint 放寬為 NOTE。
"""
# 包含 401, 403, 422 以及 格式錯誤的 400 (BusinessError)
UPLOAD_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | PERMISSION_ERROR_403
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError, description="業務邏輯錯誤", examples={"格式不符": "僅支援上傳圖片格式 (JPG, PNG, GIF, WEBP)"}
    ),
)


# =========================================
#  List API (列出所有檔案)
# =========================================
LIST_SUMMARY = "列出所有上傳檔案（分頁）"
LIST_DESC = """
## 功能說明
Admin 分頁列出系統內上傳的圖片檔案，含綁定狀態。

## 查詢參數
- `page` / `per_page`：分頁（`per_page` 最大 100）
- `bound_status`：`all`（預設，全部）、`bound`（已引用）、`orphan`（孤兒）

## 回應格式
`PageResponseSchema`：`data.items` 為當頁檔案；`data.total` 依 `bound_status` 為對應總筆數。

## 欄位說明
- `is_bound = true`：被筆記附件表、食物或運動項目引用
- `is_bound = false`：孤兒檔案
- `resource_type` / `resource_id` 為過渡期欄位，不代表綁定狀態；請以 `is_bound` 為準
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401,
)

# =========================================
#  Delete API (刪除單一檔案)
# =========================================
DELETE_SUMMARY = "刪除單一檔案"
DELETE_DESC = """
## 功能說明
刪除指定 ID 的圖片檔案（磁碟 + 資料庫）。

## 限制
- 只能刪除自己上傳的檔案
- 只能刪除**未被使用**的檔案（`is_bound = false`）
- 若圖片仍嵌入在筆記或其他資源中，請先將圖片從內容移除後再刪除
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | doc_from_exc(NotFoundError, description="找不到檔案", examples={"找不到": "找不到該檔案，或無權限刪除"})
    | doc_from_exc(
        BusinessError,
        description="檔案仍在使用中",
        examples={"使用中": "此檔案仍被使用中，請先從內容中移除後再刪除"},
    ),
)

# =========================================
#  Purge Orphans API (清除孤兒檔案)
# =========================================
PURGE_ORPHANS_SUMMARY = "清除所有孤兒檔案"
PURGE_ORPHANS_DESC = """
## 功能說明
一次刪除目前使用者所有**未被使用**的孤兒圖片（磁碟 + 資料庫）。

孤兒定義：未被 `note_file_attachments`、食物 `image_file_id`、運動 `image_file_id` 任一引用。

## 使用情境
- 上傳後卻未嵌入任何內容的圖片
- 從筆記中刪除後不再被引用的圖片

回傳 `deleted_count` 表示實際刪除的檔案數量。
"""
PURGE_ORPHANS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401,
)


# =========================================
#  Serve API (讀取/顯示圖片)
# =========================================
SERVE_SUMMARY = "[公開] 讀取/顯示圖片"
SERVE_DESC = """
## 功能說明
透過 UUID 檔名讀取並回傳實體圖片檔案。

## 💡 隱晦式安全 (Security by Obscurity)
此 API **不需攜帶 Token**，以便前端 `<img>` 標籤能直接無縫渲染。
安全性由 32 位數的隨機 UUID 檔名來保證，無法被輕易猜解或列舉。
"""
# 因為是公開的，所以沒有 401/403，只有 404
SERVE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="檔案不存在", examples={"找不到圖片": "找不到該圖片檔案"}),
)
