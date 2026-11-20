from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import NotFoundError, ShippingFieldsError

LIST_SUMMARY = "[Admin] Shipping Method 列表"
LIST_DESC = "包含停用但未刪除的 Shipping Method，依 sort_order、id 遞增；受限靜態集合，不分頁。"
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | doc_from_exc(NotFoundError)
)
CREATE_SUMMARY = "[Admin] 建立 Shipping Method"
CREATE_DESC = "宅配不可指定品牌，超商取貨必須指定品牌。金額為新台幣非負整數元；免運門檻 null 表示不免運。"
CREATE_RESPONSES = LIST_RESPONSES | VALIDATION_ERROR_422
PATCH_SUMMARY = "[Admin] 更新 Shipping Method"
PATCH_DESC = "欄位可省略；free_shipping_threshold 可送 null 清除。改配送種類時須同時維持品牌一致性。"
PATCH_RESPONSES = CREATE_RESPONSES | doc_from_exc(ShippingFieldsError)
DELETE_SUMMARY = "[Admin] 刪除 Shipping Method"
DELETE_DESC = "軟刪除，不影響既有 Order 的配送副本。"
DELETE_RESPONSES = LIST_RESPONSES | VALIDATION_ERROR_422
