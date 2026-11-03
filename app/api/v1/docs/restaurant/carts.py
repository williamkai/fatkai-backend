from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import ConflictError, NotFoundError

_BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | VALIDATION_ERROR_422
)
_SESSION_NOT_FOUND = "訂購餐次不存在或未開放"
_ITEM_NOT_FOUND = "這道菜色不在此訂購餐次中"

SET_SUMMARY = "設定購物車菜色份數"
SET_DESC = """
設定本人購物車中一道菜的份數，0 表示移除。只有增加時檢查接單狀態、停止新增、每人上限與可用量；
減少及維持原數量不受這些限制。第一份建立購物車並開始保留，修改不重設到期時間；移除最後一份會結束購物車。
購物車結束或沒有購物車時回傳 null。只需登入，不需要任何模組。
"""
SET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    _BASE_RESPONSES
    | doc_from_exc(
        NotFoundError,
        description="餐次未開放或菜色不在此餐次",
        examples={"餐次未開放": _SESSION_NOT_FOUND, "菜色不存在": _ITEM_NOT_FOUND},
    )
    | doc_from_exc(
        ConflictError,
        description="接單狀態、每人上限或可用量不允許增加",
        examples={
            "餐次停止接單": "本餐次已停止接單",
            "菜色停止供應": "這道菜已停止供應",
            "購物車台數上限": "最多只能同時保留 N 台購物車",
            "購物車份數上限": "所有購物車合計最多 N 份",
            "可用量不足": "可用量不足，目前最多可選 N 份",
        },
    ),
)

GET_SUMMARY = "取得本餐次的購物車"
GET_DESC = "回傳本人在此訂購餐次的有效購物車；沒有或已到期時回傳 null，不會修改過期購物車。"
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    _BASE_RESPONSES
    | doc_from_exc(NotFoundError, description="餐次未開放", examples={"餐次未開放": _SESSION_NOT_FOUND}),
)

LIST_SUMMARY = "列出我的購物車"
LIST_DESC = "依供餐日、取餐開始與餐次 ID 排序，回傳本人所有有效購物車、使用量及目前的每人上限。"
LIST_RESPONSES: dict[int | str, dict[str, Any]] = _BASE_RESPONSES
