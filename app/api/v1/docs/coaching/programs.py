from typing import Any, cast

from app.api.v1.docs.coaching._shared import (
    COACH_BASE_RESPONSES,
    NOT_FOUND_RESPONSES,
    TRAINING_REPLACE_PROGRAM_RESPONSES,
    TRAINING_WRITE_RESPONSES,
)

_COMMON = """
## 週期計畫
一段指導關係同時最多一個啟用中的計畫，週一到週日七格（ISO 星期：週一=1…週日=7），
每格自己保存內容；沒列出的星期或空內容代表休息，只放 `note` 可表示有氧等文字安排。
格子內容可直接帶入，或用 `from_template_id` 從自己的模板庫**複製快照**。

## 授權
操作者必須是這段**有效**關係的教練；關係不存在、不是你擔任教練或已解除一律 404。
關係解除後計畫立即失效。
"""

REPLACE_SUMMARY = "建立或取代學員的週期計畫"
REPLACE_DESC = (
    """
## 功能說明
`PUT` 建立計畫；已有啟用中的計畫則整份取代（舊的軟刪除、版本號延續舊計畫並加 1），重送結果相同。
需持有 **FITNESS_COACHING** 與 **EXERCISE_LIB**（管理員免檢）。
"""
    + _COMMON
)
REPLACE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], TRAINING_REPLACE_PROGRAM_RESPONSES
)

GET_SUMMARY = "取得學員的週期計畫"
GET_DESC = (
    """
## 功能說明
教練取得這段關係目前啟用中的計畫（只列有內容的星期，動作附名稱與可用狀態）；尚未建立回 404。
需持有 **FITNESS_COACHING**（管理員免檢）。
"""
    + _COMMON
)
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)

PATCH_SUMMARY = "逐格調整學員的週期計畫"
PATCH_DESC = (
    """
## 功能說明
只替換列出的星期（整格取代，包含次數與重量等目標）；空內容代表把那天改為休息。
必須帶 `expected_version`，不符回 409，成功後版本加 1。需持有 **FITNESS_COACHING** 與 **EXERCISE_LIB**（管理員免檢）。
"""
    + _COMMON
)
PATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], TRAINING_WRITE_RESPONSES)

DELETE_SUMMARY = "刪除學員的週期計畫"
DELETE_DESC = (
    """
## 功能說明
教練隨時可刪除（只做刪除，不做暫停）；刪除後學員不再取得這份計畫，已保存的本人 Workout Log 不受影響。
需持有 **FITNESS_COACHING**（管理員免檢）。
"""
    + _COMMON
)
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)
