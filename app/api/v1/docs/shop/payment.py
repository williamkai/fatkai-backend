from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.shop._shared import PUBLIC_BASE_RESPONSES
from app.core.exceptions import (
    NotFoundError,
    OrderStateConflictError,
    PaymentAttemptsExhaustedError,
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
