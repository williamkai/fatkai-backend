from typing import Any, cast

from app.api.v1.docs.coaching._shared import (
    COACH_BASE_RESPONSES,
    NOT_FOUND_RESPONSES,
    TRAINING_WRITE_RESPONSES,
)

_COMMON = """
## 特別安排
某段關係、某個臺北曆日的課表，**整天取代**週期計畫該天（不是加在後面；要加動作請複製原內容再加）。
同一關係同一日期最多一筆有效；日期必須是今天以後。內容的 `note` 就是說明為何特別安排的備註，學員端會顯示。
操作者必須是這段**有效**關係的教練（否則 404）。
"""

CREATE_SUMMARY = "建立特別安排"
CREATE_DESC = (
    """
## 功能說明
內容來源三擇一：直接帶 `content`、`from_template_id`（複製模板快照）、`from_program_weekday`（複製目前計畫的某個星期）。
該日已有特別安排回 409。需持有 **FITNESS_COACHING** 與 **EXERCISE_LIB**（管理員免檢）。
"""
    + _COMMON
)
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], TRAINING_WRITE_RESPONSES)

LIST_SUMMARY = "列出關係的特別安排"
LIST_DESC = (
    """
## 功能說明
分頁列出這段關係的特別安排摘要（預設每頁 20、最多 100，依日期由舊到新），可用 `from_date` 只看某日之後。
需持有 **FITNESS_COACHING**（管理員免檢）。
"""
    + _COMMON
)
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)

GET_SUMMARY = "取得特別安排詳情"
GET_DESC = (
    """
## 功能說明
取得單筆特別安排與組數目標（動作附名稱與可用狀態）。需持有 **FITNESS_COACHING**（管理員免檢）。
"""
    + _COMMON
)
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)

UPDATE_SUMMARY = "修改特別安排"
UPDATE_DESC = (
    """
## 功能說明
可改日期（須今天以後、不得與其他特別安排重複）與／或整份取代內容。日期已過的特別安排不可修改（400），但可以刪除。
需持有 **FITNESS_COACHING** 與 **EXERCISE_LIB**（管理員免檢）。
"""
    + _COMMON
)
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], TRAINING_WRITE_RESPONSES)

DELETE_SUMMARY = "刪除特別安排"
DELETE_DESC = (
    """
## 功能說明
教練隨時可刪除；刪除後該日回到週期計畫。需持有 **FITNESS_COACHING**（管理員免檢）。
"""
    + _COMMON
)
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)
