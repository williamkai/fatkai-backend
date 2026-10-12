from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.nutrition._shared import BASE_RESPONSES

LIST_SUMMARY = "查詢食物廠商清單"
LIST_DESC = """
回傳所有啟用中的食物廠商（受限靜態集合，不分頁），依 `sort_order`、`id` 排序。

建立或編輯 Public FoodItem 時，`vendor_ids` 可從此清單選擇（最多 10 個）。
編輯時可保留既有的停用廠商；新選入的廠商必須啟用。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
