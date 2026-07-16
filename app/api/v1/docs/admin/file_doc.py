# app/api/v1/docs/file_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    doc_from_exc,
)
from app.core.exceptions.types import BusinessError, NotFoundError

# =========================================
#  List API (列出所有檔案)
# =========================================
LIST_SUMMARY = "[Admin] 列出所有上傳檔案（分頁）"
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
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401,
)

# =========================================
#  Delete API (刪除單一檔案)
# =========================================
DELETE_SUMMARY = "[Admin] 刪除單一檔案"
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
PURGE_ORPHANS_SUMMARY = "[Admin] 清除所有孤兒檔案"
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
