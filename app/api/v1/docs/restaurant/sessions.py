from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import NotFoundError

# 只需登入、不掛模組守衛，所以沒有 403
_BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | VALIDATION_ERROR_422
)

LIST_SUMMARY = "查詢接單中的訂購餐次"
LIST_DESC = """
分頁列出接單中的訂購餐次：已發布且現在早於餐次收單截止。草稿、已收單、已取消、已刪除與已過截止的都不列出。
依供餐日、取餐開始時間、`id` 遞增排序（最近的一餐在最前面），不提供篩選。只需登入，不需要任何模組。
時間一律回傳 UTC（Z 結尾）。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = _BASE_RESPONSES

MENU_SUMMARY = "取得訂購餐次的菜單"
MENU_DESC = """
回傳餐次資訊與菜色列表；已發布與已收單的餐次都讀得到，截止已過或已收單時 `is_accepting_orders` 為 false。
菜色依加入餐次的順序排列：已刪除的 Menu Item 不列出；停用的照常列出、照常販售；
`is_open_for_new` 為 false 表示已停止供應，不能加入。`available_qty` 為備料量扣除已售與有效保留，最低為 0。
價格與每份營養素是 Menu Item 目前的值，結帳時才快照。
"""
MENU_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    _BASE_RESPONSES
    | doc_from_exc(
        NotFoundError,
        description="草稿、已取消、已刪除或不存在的訂購餐次",
        examples={"未開放": "訂購餐次不存在或未開放"},
    ),
)
