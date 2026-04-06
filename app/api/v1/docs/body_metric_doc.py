from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError

# 共用基底
BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | PERMISSION_ERROR_403
)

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
"""
CREATE_RESPONSES = (
    BASE_RESPONSES
    | VALIDATION_ERROR_422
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
⚠️ 若修改了 `weight`、`height` 或 `activity_level`，系統將自動觸發重新計算該筆紀錄的 BMR 與 TDEE。
"""
UPDATE_RESPONSES = (
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到該紀錄")
    | doc_from_exc(AccessDeniedError, description="無權修改此紀錄")
)

# =========================================
#  Delete API (刪除)
# =========================================
DELETE_SUMMARY = "刪除身體數據"
DELETE_DESC = """
## 功能說明
永久刪除該筆身體數據紀錄。
"""
DELETE_RESPONSES = (
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到該紀錄")
    | doc_from_exc(AccessDeniedError, description="無權刪除此紀錄")
)
