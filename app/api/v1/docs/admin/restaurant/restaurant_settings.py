from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422

GET_SUMMARY = "[Admin] 查詢餐廳設定"
GET_DESC = "讀取購物車保留時長、付款緩衝與每人上限；整間餐廳只有一組設定。"
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES)

PATCH_SUMMARY = "[Admin] 更新餐廳設定"
PATCH_DESC = (
    "部分修改餐廳設定，只改有帶的欄位，與現有值相同不算修改。"
    "修改只影響之後建立的購物車；已存在的購物車維持建立時算好的到期時間。"
)
PATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
