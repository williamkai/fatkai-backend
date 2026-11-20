from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.shop._shared import PUBLIC_BASE_RESPONSES
from app.core.exceptions import (
    NotFoundError,
    OrderStateConflictError,
    PaymentAttemptsExhaustedError,
    PaymentNotificationInvalidError,
    PaymentWindowClosedError,
    RedisUnavailableError,
    ServiceUnavailableError,
)

START_SUMMARY = "發起 Order 的 Payment"
START_DESC = (
    "需登入、不需 Module；只可為自己的 Order 發起 Payment，他人與不存在皆回 404。"
    "Order 須為 pending_payment、距付款期限超過 30 分鐘，且既有 Payment 少於 99 筆；"
    "每次建立新的 pending Payment，先前的 pending Payment 改為 superseded。"
    "到期時先保存 expired，再回 409；狀態不符的 data 含 status、fulfilment_status。"
    "回傳 action_url 與十二個已簽章 fields，瀏覽器應以表單 POST 前往綠界付款頁。"
    "每位 User 預設每 60 秒最多發起 10 次；本端點不將 Order 標為 paid。"
)
START_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | PUBLIC_BASE_RESPONSES
    | doc_from_exc(NotFoundError)
    | doc_from_exc(
        OrderStateConflictError,
        variants=[OrderStateConflictError, PaymentWindowClosedError, PaymentAttemptsExhaustedError],
    )
    | doc_from_exc(ServiceUnavailableError, variants=[ServiceUnavailableError, RedisUnavailableError]),
)

NOTIFY_SUMMARY = "接收 ECPay Payment 通知（免登入）"
NOTIFY_DESC = (
    "接收 application/x-www-form-urlencoded，所有原始欄位（含未知欄位及空值）皆參與驗簽。"
    "最多 50 個欄位，名稱最多 50 字元、值最多 500 字元。簽章、商店或交易編號不符回 400。"
    "以 Order → Payment 順序鎖定，套用 lazy expiry；已付款一律保存，無法套用時標記 needs_refund。"
    "已處理或無須變更皆回 text/plain 的 1|OK；正式環境忽略模擬付款。"
    "與瀏覽器導回共用 IP 限流，預設每 60 秒 300 次。"
)
NOTIFY_RESPONSES = (
    PUBLIC_BASE_RESPONSES
    | doc_from_exc(PaymentNotificationInvalidError)
    | doc_from_exc(RedisUnavailableError)
    | {200: {"description": "已處理通知", "content": {"text/plain": {"example": "1|OK"}}}}
)
RESULT_SUMMARY = "ECPay 付款後瀏覽器導回（免登入）"
RESULT_DESC = (
    "只讀取 MerchantTradeNo，不驗證付款、不查詢或修改資料。"
    "符合 Shop 交易編號格式時以 303 導回 /shop/orders/{order_number}?payment=returned，"
    "缺少或格式不符則導回 /shop/orders；其他欄位忽略。"
)
RESULT_RESPONSES = (
    PUBLIC_BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(RedisUnavailableError)
    | {303: {"description": "導回前端 Order 頁", "headers": {"Location": {"schema": {"type": "string"}}}}}
)
