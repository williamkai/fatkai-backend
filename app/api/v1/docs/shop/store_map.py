from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.shop._shared import PUBLIC_BASE_RESPONSES
from app.core.exceptions import (
    NotFoundError,
    RedisUnavailableError,
    ServiceUnavailableError,
    StoreMapSessionNotFoundError,
    StoreMapUnsupportedError,
)

_BASE: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401 | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError) | doc_from_exc(RedisUnavailableError),
)
CREATE_SUMMARY = "建立 ECPay 門市地圖 session"
CREATE_DESC = (
    "session 綁定登入 User、15 分鐘到期。瀏覽器將 fields 以表單 POST 至 action_url，請勿用 iframe；"
    "不建立物流訂單。OK 無官方門市地圖。"
)
CREATE_RESPONSES = (
    _BASE
    | doc_from_exc(StoreMapUnsupportedError)
    | PUBLIC_BASE_RESPONSES
    | doc_from_exc(ServiceUnavailableError, variants=[ServiceUnavailableError, RedisUnavailableError])
)
CALLBACK_SUMMARY = "ECPay 門市選擇回傳（免登入）"
CALLBACK_DESC = (
    "跨站表單 POST，不需要 Cookie 或 CheckMacValue。只接受已知 session 與相符商店、交易編號、子類型，且僅寫入一次。"
    "303 回前端 /shop/checkout，帶 store_map_token；"
    "欄位不合格、session 無效或重送則帶 store_map_error=invalid_session。"
    "這不是付款或物流證明。"
)
CALLBACK_RESPONSES = (
    PUBLIC_BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError)
    | doc_from_exc(RedisUnavailableError)
    | {303: {"description": "回前端 checkout", "headers": {"Location": {"schema": {"type": "string"}}}}}
)
FETCH_SUMMARY = "領取已選門市"
FETCH_DESC = (
    "僅建立 session 的 User 可領取一次。尚未選擇、過期、不存在、其他 User 或已領取皆為相同 404；"
    "失敗不消耗他人的 session。"
)
FETCH_RESPONSES = _BASE | doc_from_exc(StoreMapSessionNotFoundError)
