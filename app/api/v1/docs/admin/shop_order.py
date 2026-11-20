from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import NotFoundError, OrderStateConflictError

_BASE: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError)
)
LIST_SUMMARY = "[Admin] Order 列表"
LIST_DESC = (
    "分頁與排序同前台，另可依 fulfilment_status、order_number（精確值或前綴）篩選，回傳 buyer user_id。"
    "所有逾期 pending_payment 以批次更新保存為 expired，再計數與篩選。"
)
LIST_RESPONSES = _BASE
DETAIL_SUMMARY = "[Admin] Order 詳細資料"
DETAIL_DESC = (
    "同前台完整副本資料與 can_start_payment、latest_payment_status，另含 user_id；讀取會保存 lazy expiry。"
    "payments 依建立時間由舊到新，包含 merchant_trade_no、provider_trade_no、amount、status、"
    "needs_refund、paid_at、created_at；不公開 provider_payload。"
)
DETAIL_RESPONSES = _BASE
SHIP_SUMMARY = "[Admin] 出貨"
SHIP_DESC = "僅 paid 且 unfulfilled 可出貨；保存 tracking_number、shipped_at，fulfilment_status 改為 shipped。"
SHIP_RESPONSES = _BASE | doc_from_exc(OrderStateConflictError)
COMPLETE_SUMMARY = "[Admin] 完成履約"
COMPLETE_DESC = "僅 shipped 可改為 completed。不提供 Admin 取消或標記 paid 的功能。"
COMPLETE_RESPONSES = SHIP_RESPONSES
