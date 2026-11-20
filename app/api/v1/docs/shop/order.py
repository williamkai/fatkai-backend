from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import NotFoundError, OrderStateConflictError

BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError)
)
LIST_SUMMARY = "查詢自己的 Order"
LIST_DESC = (
    "需登入、不需 Module。依 created_at、id 由新到舊；page 預設 1、per_page 預設 20（最多 100），可依 status 篩選。"
    "批次保存到期的 pending_payment 為 expired 後再計數與篩選；item_count 是數量總和，summary 是第一筆商品名稱副本。"
)
LIST_RESPONSES = BASE_RESPONSES
DETAIL_SUMMARY = "取得自己的 Order 詳細資料"
DETAIL_DESC = (
    "以對外 order_number 查詢自己的 Order；他人與不存在相同 404。配送與明細皆為副本，到期會保存為 expired。"
    "can_start_payment 表示尚為 pending_payment、距期限超過 30 分鐘且 Payment 少於 99 筆；"
    "latest_payment_status 為最新 Payment 的狀態，尚未付款嘗試時為 null。列表不含這兩個欄位。"
)
DETAIL_RESPONSES = BASE_RESPONSES
CANCEL_SUMMARY = "取消自己的未付款 Order"
CANCEL_DESC = (
    "僅尚未到期的 pending_payment 可取消。已到期則先保存 expired，再回 409；"
    "狀態不符的 data 含 status、fulfilment_status。"
    "成功回傳詳情含 can_start_payment（false）與 latest_payment_status；不變更既有 Payment。"
)
CANCEL_RESPONSES = BASE_RESPONSES | doc_from_exc(OrderStateConflictError)
