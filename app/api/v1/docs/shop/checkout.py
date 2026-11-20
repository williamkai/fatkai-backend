from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import (
    CheckoutShippingMismatchError,
    CheckoutVariantsError,
    NotFoundError,
    OrderAmountLimitError,
    OrderNumberUnavailableError,
)
from app.core.exceptions.types import RateLimitError

_VARIANTS = {
    "result": False,
    "code": "SHOP_VARIANTS_UNPURCHASABLE",
    "message": "部分 Product Variant 已無法購買",
    "data": {
        "variants": [
            {"variant_id": 1, "product_name": "棒球帽", "variant_name": "藍色"},
            {"variant_id": 999, "product_name": None, "variant_name": None},
        ]
    },
}
_MISMATCH = {
    "result": False,
    "code": "SHOP_TOTAL_MISMATCH",
    "message": "金額已變更，請確認最新金額後重新結帳",
    "data": {"subtotal": 1000, "shipping_fee": 80, "total": 1080},
}
_BASE: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError)
    | doc_from_exc(OrderAmountLimitError)
    | doc_from_exc(CheckoutVariantsError),
)
_BASE[409]["content"]["application/json"] = {"examples": {"無法購買": {"value": _VARIANTS}}}
PREVIEW_SUMMARY = "預覽 Checkout 金額"
PREVIEW_DESC = (
    "需登入但不需 Module；完全不寫入。1–50 個不重複的 Product Variant，每項數量 1–99。"
    "與公開 Cart 相同的可購買規則；任一失效或未知規格整包失敗，data.variants 列出 ID 與已知名稱。"
    "未指定 Shipping Method 時 shipping_fee、total 為 null；達免運門檻即免運。金額為整數元，上限 2147483647。"
)
PREVIEW_RESPONSES = _BASE
CREATE_SUMMARY = "建立 Order"
CREATE_DESC = (
    "需登入但不需 Module；先驗證全部規格、啟用中的 Shipping Method、自己的 Shipping Address 及種類／品牌一致性，"
    "再比較 expected_total。金額不符回 409 與最新 subtotal、shipping_fee、total。"
    "一次交易建立 Order 與 Order Line，保存名稱、價格與配送資料副本，付款期限為建立後 24 小時。"
    "每 User 預設每分鐘 5 次，跨 IP 共用。此端點不建立 Payment，也不標記付款成功。"
)
CREATE_RESPONSES = (
    _BASE
    | doc_from_exc(CheckoutShippingMismatchError)
    | doc_from_exc(RateLimitError)
    | doc_from_exc(OrderNumberUnavailableError)
)
CREATE_RESPONSES[409] = dict(_BASE[409]) | {
    "content": {
        "application/json": {
            "examples": {
                "無法購買": {"value": _VARIANTS},
                "金額不符": {"value": _MISMATCH},
            }
        }
    }
}
