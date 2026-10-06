from typing import Any, cast

from app.api.v1.docs.coaching._shared import COACH_BASE_RESPONSES, NOT_FOUND_RESPONSES

_SHARED_DESC = """
## 分享範圍（D3）
教練可讀學員**全部**訓練紀錄歷史（含綁定之前建立的），且 `title` 與 `note` 都會分享，`keyword` 可搜尋這兩個欄位。
體態紀錄、飲食紀錄與私人筆記不開放。回應是教練專用 DTO，不含 `user_id`、`client_uuid`，
動作只帶名稱、部位與圖片（動作是學員自己的 Fork，教練不能引用其 id）。

## 授權
- 須持有 **FITNESS_COACHING** 與 **WORKOUT_LOG** 模組（管理員免檢，但仍須是這段有效關係的教練）。
- 學員 id 一律由關係取得，不接受用戶端傳入。
- 關係不存在、不是你擔任教練、或已解除，一律 404；學員帳號停用或失去 WORKOUT_LOG 回 403。
"""

LIST_SUMMARY = "教練查看學員的訓練紀錄列表"
LIST_DESC = (
    """
## 功能說明
以有效指導關係為授權，分頁列出該學員的訓練紀錄（預設每頁 20、最多 100，依開始時間新到舊）。
可用 `start_date`／`end_date`（臺北曆日）與 `keyword` 篩選；總筆數與搜尋結果都在同一授權範圍內計算。
"""
    + _SHARED_DESC
)
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)

GET_SUMMARY = "教練查看學員的單筆訓練紀錄"
GET_DESC = (
    """
## 功能說明
取得該學員的單筆訓練紀錄；紀錄必須屬於關係中的學員且未刪除，否則 404。
"""
    + _SHARED_DESC
)
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES
)
