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
若未指定日期，系統預設採用今日（以台北時區的曆日計算，不是 UTC 日期）；`as_of_date` 同樣是台北曆日。

- **用途**：適用於取得使用者當前的 TDEE、BMR 快照，或在未測量體重的日子沿用前次數據（LOCF 原則）。
"""
GET_LATEST_RESPONSES = BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="找不到任何紀錄")
# =========================================
#  Trend API (體重趨勢分析)
# =========================================
TREND_SUMMARY = "體重趨勢分析"
TREND_DESC = """
## 功能說明
由後端計算體重的平滑趨勢與統計，讓前端避開單日波動（水分、鹽分、排便）造成的誤判；原始資料請用搜尋 API。

- **daily**：區間內每個曆日一筆。`avg_7d` 為含當日往前 7 個曆日的平均，有效筆數不足 4 筆為 `null`
  且 `low_confidence=true`；
  `trend` 為 EWMA（α=0.1），缺紀錄日沿用前一日；`deviation` = 當日體重 − 前一日趨勢，
  絕對值超過 1.0 kg 時 `flag=likely_water_fluctuation`。
- **weekly**：週一為起點的平均／最低／最高／筆數，與上週平均的差（kg、%）；
  不足 4 筆為 `low_confidence`；上週無紀錄時差值為 `null`。
- **current**：以 `end_date` 為基準。`rate_*` 為每日體重線性回歸斜率換算（**減重為正、增重為負**），
  `rate_class` 依 28 日 %/週分類（very_slow < 0.25、slow < 0.5、moderate ≤ 1.0、fast > 1.0、gaining < 0）。
  `is_plateau` 僅在今日 7 日平均 ≥ 21 天前 7 日平均 − 0.2 kg 時為 `true`，資料不足 21 天一律 `false`。
- **goal**：目標體重取 `target_weight_kg` 參數，未填則用個人檔案；皆無時為 `null`。依 28 日回歸速度 ±20% 給出日期範圍，
  方向不符（例如目標減重但體重上升）或資料不足時不給日期並回傳 `reason`。
  與 `GET /insights/energy-balance` 的 `goal_progress` 不同：本處僅依體重回歸，不含熱量資料。

查詢區間最長 366 個曆日；系統會自動往前多讀 28 天資料作為視窗，不影響回傳範圍。
"""
TREND_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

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
        ConflictError,
        description="資料衝突",
        examples={
            "日期重複": "該日期已存在身體數據紀錄，請使用更新功能。",
            "client_uuid 衝突": "用戶端識別碼衝突，請重新產生後再試一次。",
        },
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
- 第二頁起建議改帶上一頁最後一筆的 `updated_at`（作為 `since`）與 `id`（作為 `after_id`），
  改用 keyset 分頁並忽略 `page`；`after_id` 必須與 `since` 一起送出。
- 晚提交的交易可能寫入比游標更小的 `updated_at`，伺服器維持嚴格的 `updated_at > since`。
  客戶端每一輪拉取應從 `since = 已存游標 − 60 秒` 開始（第一頁不帶 `after_id`），以 `id` 冪等 upsert，
  且游標只往前推。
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
