from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.health._shared import BASE_RESPONSES
from app.core.exceptions.types import AccessDeniedError, BusinessError, ConflictError, NotFoundError

# =========================================
#  Search API (搜尋)
# =========================================
SEARCH_SUMMARY = "搜尋身體數據紀錄"
SEARCH_DESC = """
## 功能說明
取得使用者的身體數據紀錄列表，支援日期範圍與分頁。
回傳資料會由新到舊排序，並包含後端計算的 BMR 與 TDEE 快照。
"""
SEARCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

# =========================================
#  Get Last API (取得最新一筆)
# =========================================
GET_LATEST_SUMMARY = "取得最新身體數據紀錄"
GET_LATEST_DESC = """
## 功能說明
根據指定日期（`as_of_date`），取得該日期（含）之前的最新一筆身體數據紀錄。
若未指定日期，系統預設採用今日。

- **用途**：適用於取得使用者當前的 TDEE、BMR 快照，或在未測量體重的日子沿用前次數據（LOCF 原則）。
"""
GET_LATEST_RESPONSES = BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="找不到任何紀錄")
# =========================================
#  Create API (建立)
# =========================================
CREATE_SUMMARY = "新增身體數據"
CREATE_DESC = """
## 功能說明
新增單日的身體數據紀錄。
- **自動繼承**：若未提供身高或活動量，系統會自動往回找上一筆紀錄繼承。
- **自動計算**：後端會自動依據 `UserProfile` 的生日與性別，
  結合本次的體重、身高與活動量，計算並寫入 **BMR** 與 **TDEE**。

## 限制
同一天只能有一筆主要數據紀錄。若要修改請使用更新 API。
測量日期不可早於 UserProfile 的生日；生日當日視為 0 歲並可建立紀錄。
"""
_BODY_METRIC_BUSINESS_400 = doc_from_exc(
    BusinessError,
    description="業務規則拒絕",
    examples={"早於生日": "測量日期不可早於生日", "超出範圍": "計算結果超出可儲存範圍，請調整身體數據"},
)

CREATE_RESPONSES = (
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _BODY_METRIC_BUSINESS_400
    | doc_from_exc(
        ConflictError, description="資料衝突", examples={"日期重複": "該日期已存在身體數據紀錄，請使用更新功能。"}
    )
)

# =========================================
#  Update API (更新)
# =========================================
UPDATE_SUMMARY = "修改身體數據"
UPDATE_DESC = """
## 功能說明
修改已存在的身體數據紀錄。

若修改 `weight`、`height` 或 `activity_level`，系統會重新計算該筆紀錄的：

- BMR
- TDEE
- target_calories

重新計算時會沿用該筆紀錄建立時保存的 `goal_type` 與
`calorie_offset`，不會因目前 UserProfile 的飲食計畫已變更而覆寫歷史計畫快照。

- 省略 `height`／`activity_level`：保留原值
- 明確傳入 `null`：清空該欄及 BMR／TDEE／target_calories
- 重新提供完整的 `height` 與 `activity_level`：再次以該筆紀錄原有的飲食計畫快照計算
"""
UPDATE_RESPONSES = (
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _BODY_METRIC_BUSINESS_400
    | doc_from_exc(NotFoundError, description="找不到該紀錄")
    | doc_from_exc(AccessDeniedError, description="無權修改此紀錄")
)

# =========================================
#  Sync API (PWA 本地鏡像增量同步)
# =========================================
SYNC_SUMMARY = "同步身體數據異動（PWA 本地鏡像）"
SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的紀錄，**包含已刪除的紀錄**（`deleted_at` 非 null），
讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
"""
SYNC_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

# =========================================
#  Delete API (刪除)
# =========================================
DELETE_SUMMARY = "刪除身體數據"
DELETE_DESC = """
## 功能說明
軟刪除該筆身體數據紀錄（設定 `deleted_at`，不會從資料庫實際移除）。
該筆記錄仍會透過 `/sync` 端點以 `deleted_at` 非 null 的形式回傳給裝置，
供本地鏡像同步刪除狀態。
"""
DELETE_RESPONSES = (
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到該紀錄")
    | doc_from_exc(AccessDeniedError, description="無權刪除此紀錄")
)
