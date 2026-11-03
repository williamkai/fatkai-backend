from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import ConflictError, NotFoundError

_SESSION_NOT_FOUND = "訂購餐次不存在或已刪除"
_ITEM_NOT_FOUND = "這道菜色不在此訂購餐次中"
_MENU_NOT_FOUND = "菜色不存在或已刪除"
_CANCELLED = "已取消的訂購餐次不能修改"

LIST_SUMMARY = "[Admin] 查詢餐次菜色"
LIST_DESC = "依加入順序列出訂購餐次的菜色與有效保留量，包含停用或已刪除的 Menu Item；最多 50 道，不分頁。"
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到訂購餐次", examples={"餐次不存在": _SESSION_NOT_FOUND}),
)

CREATE_SUMMARY = "[Admin] 加入餐次菜色"
CREATE_DESC = "加入啟用中的 Menu Item，份數為 1～9,999；已售份數為 0 且開放新增。"
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="找不到餐次或菜色",
        examples={"餐次不存在": _SESSION_NOT_FOUND, "菜色不存在": _MENU_NOT_FOUND},
    )
    | doc_from_exc(
        ConflictError,
        description="餐次或菜色狀態不允許加入",
        examples={
            "已取消": _CANCELLED,
            "菜色已停用": "此菜色已停用，不能加入訂購餐次",
            "菜色重複": "這道菜色已在此訂購餐次中",
            "超過上限": "每個訂購餐次最多 50 道菜色",
        },
    ),
)

PATCH_SUMMARY = "[Admin] 更新餐次備料量"
PATCH_DESC = "修改份數或開放新增狀態；減少份數時不能低於已售與有效保留份數合計，相同值不算修改。"
PATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="找不到餐次或餐次菜色",
        examples={"餐次不存在": _SESSION_NOT_FOUND, "菜色不在餐次": _ITEM_NOT_FOUND},
    )
    | doc_from_exc(
        ConflictError,
        description="餐次狀態或份數不允許修改",
        examples={"已取消": _CANCELLED, "低於已售與有效保留": "備料量不能低於已售出與保留中的份數"},
    ),
)

DELETE_SUMMARY = "[Admin] 移除餐次菜色"
DELETE_DESC = "移除沒有已售份數與有效保留的菜色，過期或已結束購物車的舊明細一併刪除；移除後可重新加入。"
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="找不到餐次或餐次菜色",
        examples={"餐次不存在": _SESSION_NOT_FOUND, "菜色不在餐次": _ITEM_NOT_FOUND},
    )
    | doc_from_exc(
        ConflictError,
        description="餐次狀態、已售份數或有效保留不允許移除",
        examples={"已取消": _CANCELLED, "已有購買": "已有人購買或保留的菜色不能移除，請改為停止新增"},
    ),
)
