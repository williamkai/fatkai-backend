from typing import Any, cast

from app.api.v1.docs.base_doc import PERMISSION_ERROR_403
from app.api.v1.docs.coaching._shared import BASE_RESPONSES, BUSINESS_RESPONSES, NOT_FOUND_RESPONSES

_COMMON = """
## 解析規則（D4c）
對每一位**有效關係**的教練分別解析：該日有**特別安排**就整天取代並標示 `source=override`（`note` 為教練說明）；
否則取**週期計畫**對應的星期（`source=program`，內容為空代表休息）；沒有任何安排為 `source=none`。
日期以臺北曆日計，預設今天。關係解除後立即不再出現。

## 授權
只需登入並持有 **WORKOUT_LOG**（管理員免檢）；學員不需要任何教練模組，也不檢查教練目前是否仍持有教練模組。
純讀取，沒有寫入副作用。
"""

LIST_SUMMARY = "查詢我某天或某週的教練課表"
LIST_DESC = (
    """
## 功能說明
`date` 查某一天（預設今天），`week_of` 查該日期所在週（週一到週日）；兩者只能擇一，否則 400。
回應固定是 `days[]`，每天再依教練列出 `entries[]`；動作附名稱、部位、圖片與可用狀態。
"""
    + _COMMON
)
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | PERMISSION_ERROR_403 | BUSINESS_RESPONSES
)

DRAFT_SUMMARY = "取得可帶入訓練編輯器的課表預填"
DRAFT_DESC = (
    """
## 功能說明
指定 `relationship_id`，依 `date`（預設今天）解析出要帶入的那一份課表，轉成預填組。
帶 `program_weekday`（1–7）則直接取週期計畫的那個星期，忽略該日的特別安排。

## 匯入契約
預填的是**目標**，不是已完成的成果；前端帶入後學員可自行編輯，保存時走既有 `POST /workout-logs/`，
Public Exercise 由既有規則自動 Fork。已被刪除的動作不會出現在 `sets`，名稱列在 `unavailable_exercises`，需重新選擇。
本 API 不建立任何 Fork 或紀錄，也不追蹤來源或完成度。
"""
    + _COMMON
)
DRAFT_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | PERMISSION_ERROR_403 | NOT_FOUND_RESPONSES
)
