# app/api/v1/docs/user_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, EXTERNAL_SERVICE_ERROR_500, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import ConflictError, NotFoundError, RateLimitError, TurnstileVerificationError

# ==========================================
#  Register API (公開)
# ==========================================
REGISTER_SUMMARY = "[一般] 使用者註冊"
REGISTER_DESC = """
## 功能說明
開放給外部使用者的註冊接口。

此 API **只收 username 與 email，不收密碼**。送出後：
1. 註冊資料（email、username）會暫存在 Redis，尚不會建立 `User` 資料列。
2. 系統會寄送 email 驗證信。
3. 信箱主人點擊連結後，在連結頁自行設定密碼並呼叫 `POST /v1/auth/complete-registration`，
   系統才會建立已啟用的帳號（`is_active=true`）。

建帳完成後，系統會賦予 `user`（一般會員）權限，並清除 pending registration。
密碼不在註冊時由發起人決定，是為了避免他人以你的 Email 預先建立「密碼由他設定」的帳號。

## 限制條件
1. **Username**: 必須唯一。
2. **Email**: 必須唯一且符合格式。
"""

REGISTER_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        ConflictError,
        description="註冊失敗 (資料重複)",
        examples={
            "Email 重複": "此 Email 已經被註冊",
            "帳號重複": "此使用者名稱已經被使用",
            "Email 待驗證中": "此 Email 已在等待驗證中，請至信箱完成驗證或重新寄送驗證信",
            "帳號待驗證中": "此使用者名稱已在等待驗證中，請稍後再試或使用其他名稱",
        },
    )
    | doc_from_exc(
        TurnstileVerificationError,
        description="人機驗證失敗",
        examples={"缺少權杖": "缺少人機驗證權杖", "驗證失敗": "人機驗證失敗，請重新驗證"},
    )
    | EXTERNAL_SERVICE_ERROR_500
    | doc_from_exc(RateLimitError, description="註冊嘗試次數超過限制"),
)

# ==========================================
#  Profile API (個人檔案)
# ==========================================
GET_ME_SUMMARY = "[個人] 取得我的完整資料"
GET_ME_DESC = """
## 功能說明
取得當前登入使用者的詳細資訊。
"""

# 對應 UserService.get_me 的邏輯
GET_ME_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | doc_from_exc(NotFoundError, description="找不到該使用者的資料", examples={"使用者不存在": "使用者不存在"}),
)

UPDATE_ME_SUMMARY = "[個人] 更新我的個人檔案"
UPDATE_ME_DESC = """
## 功能說明
修改使用者的個人擴充資訊 (UserProfile)。

可選欄位 `preferences` 用於 UI 偏好（如飲食紀錄搜尋捷徑）：
- 未送 `preferences` 時，既有偏好不變。
- `preferences.diet_log.search_keywords` 為**整包替換**（前端送完整有序列表）。
- `preferences.food_recommendation` 為食物推薦的「我的預設」，由使用者明確儲存，不含每日絕對值 `min`／`max`：
  - 省略的欄位代表不變；明確 `null` 與未知欄位回 422。
  - 清單 `exclude_allergens`、`exclude_category_ids`、`vendor_ids`、`channels` 為**整包替換**，清空請送空陣列。
  - `calories`、`protein`、`fat`、`carbohydrates` 各為**整組替換**，不與既有設定逐欄合併。
  - 營養素容許值是相對於前端算出的剩餘量的偏移量，`mode` 為
    `target`（達標）、`max_only`（只設上限）、`unlimited`（不限制）：
    - 熱量 `calories`：單位為**百分比（%，0～100，1 位小數）**，
      欄位 `lower_tolerance_pct`、`upper_tolerance_pct`；
      `min = 剩餘量 × (1 − lower/100)`、`max = 剩餘量 × (1 + upper/100)`。
    - 蛋白質 `protein`、脂肪 `fat`、碳水 `carbohydrates`：單位為**公克（g，0～500，1 位小數）**，
      欄位 `lower_tolerance_g`、`upper_tolerance_g`；
      `min = 剩餘量 − lower`、`max = 剩餘量 + upper`。
    - `target` 必須同時提供下限與上限；`max_only` 只可提供上限；`unlimited` 不可提供容許值。
  - 清單上限：`exclude_category_ids`、`vendor_ids`、`channels` 最多 10 項；
    `exclude_allergens` 上限為 `Allergen` 成員數（與推薦端點一致）。重複項目去重並保留首次順序。
"""

# Update Me 接收 UserProfileUpdate，會有 422 驗證錯誤
UPDATE_ME_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | VALIDATION_ERROR_422
)


# ==========================================
#  Module Self-Service (模組廣場)
# ==========================================
MODULES_SUMMARY = "[個人] 查看模組廣場與狀態"
MODULES_DESC = """
## 功能說明
列出系統目前開放的所有功能模組，並標示使用者當前的申請狀態。
"""

# 只有基本的權限驗證
MODULES_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], AUTH_ERROR_401)

APPLY_SUMMARY = "[個人] 申請開通模組"
APPLY_DESC = """
## 功能說明
對指定的模組代碼 (例如: `DIET_LOG`, `WORKOUT_LOG`) 提出使用申請。
代碼為大寫，與 `GET /users/modules` 回傳的 `code` 相同。
"""

# 對應 UserService.apply_module 的邏輯
APPLY_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="模組申請失敗", examples={"模組不存在": "該模組不存在或未開放申請"}),
)
