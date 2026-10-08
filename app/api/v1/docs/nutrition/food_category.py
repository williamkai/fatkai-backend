from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.nutrition._shared import BASE_RESPONSES

LIST_SUMMARY = "查詢食物分類清單"
LIST_DESC = """
回傳所有啟用中的食物分類（受限靜態集合，不分頁），依 `sort_order`、`id` 排序。

建立或編輯 Public FoodItem 時，`category_id` 只能從此清單選擇。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
