from typing import Any, cast

from app.api.v1.docs.coaching._shared import (
    COACH_BASE_RESPONSES,
    NOT_FOUND_RESPONSES,
    TRAINING_CREATE_TEMPLATE_RESPONSES,
    TRAINING_WRITE_RESPONSES,
)

_CONTENT_DESC = """
## 內容結構
`title`、`note`（最多 200 字）與依序的 `sets`；每組是**目標**：`exercise_id`、`reps` 必填，
`weight`、`rpe`（1–10）、`rest_seconds`、`note` 選填。動作只能是存活的 **Public Exercise**
（教練的 Private Exercise 或他人的 Fork 會被拒絕，400）。組數上限與單次訓練相同（100）。

## 模組權限
須持有 **FITNESS_COACHING** 與 **EXERCISE_LIB**（管理員免檢）。
"""

CREATE_SUMMARY = "建立訓練模板"
CREATE_DESC = (
    """
## 功能說明
在自己的模板庫建立模板，跨學員重用；模板只有教練本人可見。之後複製到計畫或特別安排的內容是**快照**，
模板日後修改或刪除都不影響已複製的內容。
"""
    + _CONTENT_DESC
)
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], TRAINING_CREATE_TEMPLATE_RESPONSES
)

LIST_SUMMARY = "列出我的訓練模板"
LIST_DESC = """
## 功能說明
分頁列出自己的模板（預設每頁 20、最多 100，依更新時間新到舊），可用 `keyword` 搜尋標題。
列表只含摘要（標題、備註、版本、組數），詳情請用 `GET /coaching/templates/{id}`。

## 模組權限
須持有 **FITNESS_COACHING**（管理員免檢）。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES)

GET_SUMMARY = "取得訓練模板詳情"
GET_DESC = """
## 功能說明
取得自己的模板與組數目標，動作附名稱、部位與圖片；動作已被刪除時 `exercise_available=false`。
別人的模板一律視為不存在（404）。

## 模組權限
須持有 **FITNESS_COACHING**（管理員免檢）。
"""
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)

UPDATE_SUMMARY = "修改訓練模板"
UPDATE_DESC = (
    """
## 功能說明
有帶的欄位才修改；`sets` 一旦提供就**全量替換**。必須帶 `expected_version`（呼叫端看到的內容版本），
與目前版本不符回 409，成功後版本加 1。
"""
    + _CONTENT_DESC
)
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], TRAINING_WRITE_RESPONSES)

DELETE_SUMMARY = "刪除訓練模板"
DELETE_DESC = """
## 功能說明
軟刪除自己的模板。已複製到週期計畫或特別安排的內容是快照，不受影響，所以隨時可以刪除。

## 模組權限
須持有 **FITNESS_COACHING**（管理員免檢）。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)
