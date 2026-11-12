from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import NotFoundError, ShippingAddressLimitError, ShippingFieldsError

_BASE: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError)
)
LIST_SUMMARY = "查詢自己的 Shipping Address"
LIST_DESC = (
    "只回傳自己的未刪除資料，支援 kind、store_brand 篩選；預設優先，再依 created_at、id 由新到舊。"
    "每 User 最多 20 筆，不分頁。"
)
LIST_RESPONSES = _BASE
CREATE_SUMMARY = "建立 Shipping Address"
CREATE_DESC = "宅配須完整地址且無門市欄位；取貨須完整門市且無宅配欄位。電話須 09 開頭十碼；各種類第一筆自動預設。"
CREATE_RESPONSES = _BASE | doc_from_exc(ShippingAddressLimitError)
PATCH_SUMMARY = "更新自己的 Shipping Address"
PATCH_DESC = "kind 不可修改。is_default=true 在同一交易清除自己同種類的原預設。合併既有資料後仍須符合配送種類欄位規則。"
PATCH_RESPONSES = _BASE | doc_from_exc(ShippingFieldsError)
DELETE_SUMMARY = "刪除自己的 Shipping Address"
DELETE_DESC = "軟刪除；其他 User 的 ID 與不存在的 ID 都回傳相同 404。刪除預設後不自動指定另一筆。"
DELETE_RESPONSES = _BASE
