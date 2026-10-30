from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import (
    AuthenticationError,
    BusinessError,
    ModuleUnavailableError,
    NotFoundError,
    RateLimitError,
    RedisUnavailableError,
)

# 全檔 Public；靠 token 存取，不掛 CurrentUser／require_module，檢查 Host 狀態、Module 維護與 Rate Limit
TOKEN_NOT_FOUND_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(NotFoundError, description="邀請連結無效", examples={"token 不存在": "邀請連結無效"})
    | doc_from_exc(RateLimitError, description="訪客端請求過於頻繁")
    | doc_from_exc(
        AuthenticationError,
        description="Host 帳號已被停用",
        examples={"Host 帳號停用": "帳號已被停用"},
    )
    | doc_from_exc(
        ModuleUnavailableError,
        description="DATE_INVITE 模組維護中，或無法確認 Redis 狀態",
        variants=[ModuleUnavailableError, RedisUnavailableError],
    ),
)

# =========================================
#  Get Guest View API
# =========================================
GET_VIEW_SUMMARY = "依 token 取得目前應顯示的畫面"
GET_VIEW_DESC = """
## 功能說明
訪客端唯一的「讀」入口，依任務與此受邀者目前的狀態，回傳前端該渲染哪個畫面 (`view`)。
前端**純粹依 `view` 切換元件**，不自行用時間判斷任務是否過期或已定案。

## 風格
回應同時附上所屬任務的 `style`（`normal`／`cute`…）與 `style_extra`（風格專屬參數），
前端依此決定 `view=form` 時要渲染單純選填表單，還是分步驟的對話式流程。

## `view` 值域
- **`form`**：任務進行中 (`open`) 且尚未過期，顯示填寫表單。
- **`expired`**：任務進行中但已超過 `expires_at`，連結已失效。
- **`withdrawn`**：訪客已表示不參加／已撤回。
- **`finalized_rsvp`**：任務已定案 (`finalized`)，活動尚未開始，等待此訪客確認出席。
- **`finalized_confirmed`**：任務已定案，此訪客已確認出席。
- **`trip_recap`**：任務已定案，且定案日期已過、尚未超過定案後 30 天。

已定案任務的 Guest token 有效至 `finalized_date + 30`（台北日曆日，含當天）；
第 31 天起 view／response／RSVP 全部回 404 `RES_NOT_FOUND`，訊息「邀請連結無效」，不回傳邀請內容。
Host 端不受此期限影響。

## 權限
免登入；訪客 token 放在 `X-Guest-Token` header（不進 URL，避免寫入存取日誌）。
無效、已刪除或超過定案後 30 天時視為找不到資源（404）。
Host 停用回 401 `AUTH_FAILED`；DATE_INVITE 維護中回 503 `MODULE_UNAVAILABLE`；
無法確認 Redis 狀態時回 503 `SYS_REDIS_UNAVAILABLE`，三個 Guest 入口皆適用。
"""
GET_VIEW_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], VALIDATION_ERROR_422 | TOKEN_NOT_FOUND_RESPONSES
)


# =========================================
#  Submit Guest Response API
# =========================================
SUBMIT_RESPONSE_SUMMARY = "定案前提交／覆蓋回覆"
SUBMIT_RESPONSE_DESC = """
## 功能說明
任務定案前 (`status=open`)，訪客提交或覆蓋自己的地點與時段偏好，或直接表示不參加。
可重複呼叫覆蓋前次回覆，覆蓋方式為整筆取代（非局部合併）。

## 欄位規則
- **`attending=true`**：`selected_location_id` 必填，且須為此任務候選地點清單裡的項目；
  `selected_time_slots` 必填至少一筆（上限 10 筆），每筆日期須落在任務可赴約時間區間內。
- **`attending=false`**：`selected_location_id` 與 `selected_time_slots` 皆不可提供。
- **`message`**：選填的文字回覆／建議，`attending` 為 `true` 或 `false` 皆可填寫。

## 限制
- 任務已定案 (`status=finalized`) 時不可再提交，需改用 `POST /guest/rsvp` 確認出席。
- 超過任務 `expires_at` 後提交一律回傳 400（違反業務規則）。
"""
SUBMIT_RESPONSE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | TOKEN_NOT_FOUND_RESPONSES
    | doc_from_exc(
        NotFoundError,
        description="邀請連結無效，或選擇的地點不屬於此任務",
        examples={"token 不存在": "邀請連結無效", "地點不存在": "選擇的地點不屬於此任務"},
    )
    | doc_from_exc(
        BusinessError,
        description="違反業務規則",
        examples={
            "已定案": "此邀請已定案，請改用確認出席功能",
            "已過期": "邀請已過期",
            "日期超出範圍": "日期 2026-01-01 不在可赴約區間內",
        },
    ),
)


# =========================================
#  Submit Guest RSVP API
# =========================================
SUBMIT_RSVP_SUMMARY = "定案後確認出席或撤回"
SUBMIT_RSVP_DESC = """
## 功能說明
任務定案後 (`status=finalized`)，訪客確認是否出席最終定案結果，或事後撤回。
同一任務可同時有多位訪客確認出席（非淘汰式，非單選一人）。

## 限制
- 任務尚未定案時不可呼叫，需改用 `POST /guest/response` 提交偏好。
- 定案日期 (`finalized_date`) 已過（活動已結束）時不可再變更。
- 已定案任務不以 `expires_at` 限制讀取，但 token 僅有效至定案日期後第 30 天（含當天）。
- 超過第 30 天，view／response／RSVP 統一回 404 `RES_NOT_FOUND`。
"""
SUBMIT_RSVP_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | TOKEN_NOT_FOUND_RESPONSES
    | doc_from_exc(
        BusinessError,
        description="違反業務規則",
        examples={"尚未定案": "此邀請尚未定案", "活動已結束": "活動已結束，無法再變更"},
    ),
)
