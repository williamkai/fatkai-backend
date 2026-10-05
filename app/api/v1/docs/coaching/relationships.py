from typing import Any, cast

from app.api.v1.docs.coaching._shared import BASE_RESPONSES, NOT_FOUND_RESPONSES

# =========================================
#  List Relationships
# =========================================
LIST_SUMMARY = "列出我參與的指導關係"
LIST_DESC = """
## 功能說明
分頁列出本人參與的關係（預設每頁 20、最多 100）。`as=coach` 只列我是教練的關係，
`as=trainee` 只列我是學員的關係，不帶則兩個方向都列；`state=active|ended` 篩選有效或已解除。
每筆只附對方的最少公開身分（`user_uuid`、`nickname`），不附任何訓練資料。

## 權限
正常登入即可，不要求任何教練模組。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES)

# =========================================
#  Get Relationship
# =========================================
GET_SUMMARY = "取得單一指導關係"
GET_DESC = """
## 功能說明
關係當事人取得基本資料、對方最少身分與同意內容。不附 Workout Log。
不是當事人一律視為不存在（404）。
"""
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | NOT_FOUND_RESPONSES
)

# =========================================
#  End Relationship
# =========================================
END_SUMMARY = "解除指導關係"
END_DESC = """
## 功能說明
教練或學員任一方皆可解除（「取消關注」等同解除）。解除是永久的，重新綁定需要新的邀請與同意；
重複解除回原狀態（冪等，保留首次解除時間與解除者）。不會刪除任何人的訓練紀錄。

## 權限
正常登入即可，教練模組被撤銷或維護中仍可解除。
"""
END_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | NOT_FOUND_RESPONSES
)
