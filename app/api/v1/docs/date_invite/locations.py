from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.date_invite._shared import BASE_RESPONSES, NOT_FOUND_RESPONSES
from app.core.exceptions.types import ConflictError, NotFoundError

# =========================================
#  Create API
# =========================================
CREATE_SUMMARY = "新增地點庫項目"
CREATE_DESC = """
## 功能說明
於個人地點庫新增一筆地點，之後建立約會邀請任務時可從地點庫勾選作為候選地點，跨多個任務重複使用。

## 欄位說明
- **`image_url`** / **`image_file_id`**：二選一填寫；同時有值時以 `image_file_id`（本站已上傳檔案）為準。
- **`map_url`**：外部地圖連結（如 Google Maps 分享網址），僅接受 http(s) 網址（其他協定回 422），
  原樣儲存供前端點開新分頁，不呼叫地圖 API。
- `image_file_id` 只能指向自己上傳的檔案或管理員的素材庫資產；
  檔案不存在（例如已被管理員清除）或屬於其他使用者時一律回 404。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="圖片檔案不存在", examples={"圖片不存在": "找不到該圖片檔案"}),
)


# =========================================
#  List API
# =========================================
LIST_SUMMARY = "地點庫列表"
LIST_DESC = """
## 功能說明
取得目前使用者建立的地點庫列表，支援分頁。

## 分頁機制
預設每頁 20 筆 (`per_page`)，上限 100 筆。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Update API
# =========================================
UPDATE_SUMMARY = "編輯地點"
UPDATE_DESC = """
## 功能說明
更新地點庫項目；所有欄位皆選填，僅更新有帶入的欄位（`name` 若帶入不可為 `null`）。

## 權限
僅地點建立者本人可編輯；地點不存在或不屬於本人時回傳 404。
改用的 `image_file_id` 不存在或屬於其他使用者（非素材庫資產）時同樣回 404。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="地點或圖片檔案不存在",
        examples={"地點不存在": "找不到該地點", "圖片不存在": "找不到該圖片檔案"},
    ),
)


# =========================================
#  Delete API
# =========================================
DELETE_SUMMARY = "軟刪除地點"
DELETE_DESC = """
## 功能說明
軟刪除地點庫項目（設定 `deleted_at`，不會從資料庫實際移除）。

## 注意事項
若仍是同一 Host 未刪除且 `status=open` 任務的候選地點，回 409 `RES_CONFLICT`。
錯誤 `data.invites` 列出引用任務的 `id` 與 `title`，請先移除候選地點或刪除任務。
已定案任務不阻擋刪除，其 `location_snapshot` 與歷史關聯保留。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES
    | doc_from_exc(ConflictError, description="地點仍被尚未定案的邀請使用；data.invites 列出 id 與 title"),
)
