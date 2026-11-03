from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import BusinessError, ConflictError, NotFoundError

_NOT_FOUND = doc_from_exc(NotFoundError, description="找不到訂購餐次", examples={"不存在": "訂購餐次不存在或已刪除"})
_TIME_RULES = doc_from_exc(
    BusinessError,
    description="時間不符合規則",
    examples={
        "截止晚於取餐": "收單截止不能晚於取餐開始時間",
        "取餐區間無效": "取餐結束時間必須晚於取餐開始時間",
        "取餐日期不符": "取餐時間必須在供餐日當天（台北時間）",
        "截止已過": "收單截止必須晚於現在",
    },
)
_SLOT_TAKEN_MESSAGE = "這個供餐日已有相同餐別的訂購餐次"

LIST_SUMMARY = "[Admin] 查詢訂購餐次"
LIST_DESC = """
分頁列出訂購餐次（含已取消，不含已刪除）。`start_date`、`end_date` 依供餐日篩選且包含邊界，
可再依 `status`、`meal_type` 篩選。供餐日、取餐開始、`id` 都依 `order` 同方向排序，預設遞減。
日期範圍為 2000-01-01～2100-12-31；結束日不可早於開始日。
`is_accepting_orders` 於讀取時計算：已發布且現在早於餐次收單截止。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

GET_SUMMARY = "[Admin] 取得單一訂購餐次"
GET_DESC = """
取得未刪除的訂購餐次，包含已取消者。時間一律回傳 UTC（Z 結尾）；
截止已過仍維持原狀態，但 `is_accepting_orders` 為 false。
"""
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | _NOT_FOUND
)

CREATE_SUMMARY = "[Admin] 建立訂購餐次"
CREATE_DESC = """
新增一個供餐日與餐別的訂購餐次，一律為草稿，不能指定狀態。
三個時間必須含時區；收單截止須晚於現在且不晚於取餐開始，取餐結束須晚於開始，
取餐開始與結束須在供餐日當天（台北時間），不支援跨午夜。收單截止可在供餐日前。
同日同餐別只允許一筆未刪除且未取消的訂購餐次；已刪除或已取消者不占位。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _TIME_RULES
    | doc_from_exc(ConflictError, description="同日同餐別已占位", examples={"占位": _SLOT_TAKEN_MESSAGE}),
)

PATCH_SUMMARY = "[Admin] 更新訂購餐次"
PATCH_DESC = """
部分修改，所有欄位可省略但不可為 null；以既有值合併送入欄位後檢查時間規則。
草稿可修改全部欄位；已發布、已收單只能改三個時間；已取消者不能修改。
與既有值相同的欄位不算修改。只有收單截止確實變動時才要求晚於現在，
所以截止已過仍可調整取餐時間。變更供餐日或餐別時須符合占位限制。
"""
PATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | _TIME_RULES
    | doc_from_exc(
        ConflictError,
        description="狀態不允許修改或同日同餐別已占位",
        examples={
            "占位": _SLOT_TAKEN_MESSAGE,
            "日期餐別鎖定": "訂購餐次發布後不能修改供餐日或餐別",
            "已取消": "已取消的訂購餐次不能修改",
        },
    ),
)

DELETE_SUMMARY = "[Admin] 刪除訂購餐次草稿"
DELETE_DESC = """
只允許軟刪除草稿；已發布過者請改為取消。成功回傳 true，之後列表與單筆查詢看不到，供餐日與餐別可再使用。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | doc_from_exc(
        ConflictError,
        description="狀態不允許刪除",
        examples={"非草稿": "只能刪除草稿；已發布過的訂購餐次請改為取消"},
    ),
)

PUBLISH_SUMMARY = "[Admin] 發布或重新開放訂購餐次"
PUBLISH_DESC = """
無 request body。草稿或已收單者可發布為 published：現在必須早於餐次收單截止，
且至少要有一道開放新增的菜色（Menu Item 已刪除者不算）。
已收單者透過相同動作重新開放；截止已過時須先延後收單截止。
"""
PUBLISH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | doc_from_exc(
        ConflictError,
        description="狀態、截止時間或菜色不允許發布",
        examples={
            "狀態不符": "只有草稿或已收單的訂購餐次可以發布",
            "截止已過": "已過收單截止，請先延後收單截止再發布",
            "沒有開放新增的菜色": "至少要有一道開放新增的菜色才能發布",
        },
    ),
)

CLOSE_SUMMARY = "[Admin] 提前收單"
CLOSE_DESC = """
無 request body。只有已發布且現在早於餐次收單截止者可收單，轉成 closed 並停止接單。
截止後本來就已停止接單，拒絕再改為 closed，避免影響截止前付款但回呼晚到的 Order。
"""
CLOSE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | doc_from_exc(
        ConflictError,
        description="狀態或截止時間不允許收單",
        examples={
            "狀態不符": "只有已發布的訂購餐次可以收單",
            "截止已過": "已過收單截止，餐次已自動停止接單",
        },
    ),
)

CANCEL_SUMMARY = "[Admin] 取消訂購餐次"
CANCEL_DESC = """
無 request body。只有已發布或已收單者可取消為 cancelled，之後不能修改。
取消後仍可查詢，但不占同日同餐別，可建立新的草稿。該餐次的購物車會一併結束。草稿請直接刪除。
"""
CANCEL_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | doc_from_exc(
        ConflictError,
        description="狀態不允許取消",
        examples={"狀態不符": "只有已發布或已收單的訂購餐次可以取消；草稿請直接刪除"},
    ),
)
