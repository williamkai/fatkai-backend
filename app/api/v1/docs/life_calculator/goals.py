from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import BusinessError, NotFoundError

# =========================================
#  Search Goals API
# =========================================
SEARCH_GOALS_SUMMARY = "搜尋人生目標"
SEARCH_GOALS_DESC = "分頁列出目前使用者的人生目標，可依追蹤對象或狀態篩選。"


# =========================================
#  Sync Goals API
# =========================================
SYNC_GOALS_SUMMARY = "[PWA] 人生目標增量同步"
SYNC_GOALS_DESC = "依 updated_at 游標分頁查詢異動紀錄（含已刪除），供裝置本地鏡像追上伺服器狀態。"


# =========================================
#  Create Goal API
# =========================================
CREATE_GOAL_SUMMARY = "新增人生目標"
CREATE_GOAL_DESC = "新增一個人生目標，可選擇綁定某個追蹤對象。"


# =========================================
#  Update Goal API
# =========================================
UPDATE_GOAL_SUMMARY = "修改人生目標"
UPDATE_GOAL_DESC = (
    "修改指定人生目標的標題、目標日期、狀態、備註、綁定對象或量化欄位。"
    "`target_quantity` 設為 null 會一併清空其餘量化欄位；原本未量化的目標首次設定 `target_quantity` 時，"
    "未帶的 `current_quantity`／`quantity_step` 分別補 0／1。"
    "合併現有資料後若違反量化不變量會回 400：未量化（`target_quantity` 為 null）的目標不可單獨設定"
    "`current_quantity`／`quantity_unit`／`quantity_step`；"
    "已量化的目標不可把 `current_quantity`／`quantity_step` 清成 null。"
    "找不到目標，或目標屬於其他使用者，一律回 404。"
)


# =========================================
#  Delete Goal API
# =========================================
DELETE_GOAL_SUMMARY = "刪除人生目標"
DELETE_GOAL_DESC = "軟刪除指定人生目標。"

# 全路由需登入（CurrentUser）；Life Calculator 沒有 Module guard，因此沒有 403。
# 外人的 ID 與不存在的 ID 一律回 404，不洩漏資源是否存在（L-058）。
AUTH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | VALIDATION_ERROR_422
)
CREATE_GOAL_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError, description="違反業務規則", examples={"對象無效": "指定的追蹤對象不存在或不屬於此使用者"}
    ),
)
UPDATE_GOAL_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="違反業務規則",
        examples={
            "對象無效": "指定的追蹤對象不存在或不屬於此使用者",
            "量化欄位不一致": "未設定目標總量（target_quantity）時，不可設定累積量、單位或步進值",
        },
    )
    | doc_from_exc(NotFoundError, description="資源不存在或不屬於本人", examples={"找不到": "找不到該目標"}),
)
ITEM_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在或不屬於本人", examples={"找不到": "找不到該目標"}),
)
