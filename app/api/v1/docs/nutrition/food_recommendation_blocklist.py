from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.nutrition._shared import BASE_RESPONSES
from app.core.exceptions.types import NotFoundError
from app.features.nutrition.constants import RECOMMEND_BLOCKLIST_BATCH_MAX

_MODULE_NOTE = "須持有 **FOOD_RECOMMENDATION** 模組（管理員免檢）；模組被全域停用時回 503。黑名單只影響食物推薦。"

LIST_SUMMARY = "查詢推薦黑名單"
LIST_DESC = f"""
列出目前使用者的推薦黑名單（最新加入在前，分頁；`per_page` 預設 20、最大 100）。
每筆自帶食物名稱、品牌、圖片與分類，供黑名單頁面直接顯示。

{_MODULE_NOTE}
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

ADD_SUMMARY = "加入推薦黑名單"
ADD_DESC = f"""
將一個 Public 食物加入黑名單，之後的食物推薦不會再出現它（`bundles` 與 `pools` 皆排除）。
重複加入視為成功（冪等）。食物不存在、已下架或不是 Public 食物時回 404。

{_MODULE_NOTE}
"""
ADD_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="找不到可加入黑名單的食物"),
)

BATCH_ADD_SUMMARY = "批次加入推薦黑名單"
BATCH_ADD_DESC = f"""
一次把多個 Public 食物加入黑名單（1～{RECOMMEND_BLOCKLIST_BATCH_MAX} 個，重複的 ID 自動去除），省去逐筆呼叫。

- **全有或全無**：只要有任何一個食物不存在、已下架或不是 Public，整批不寫入並回 404，訊息列出有問題的 ID。
- 已在黑名單內的食物略過（冪等），`affected_count` 只計實際新增的筆數。

{_MODULE_NOTE}
"""
BATCH_ADD_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="清單中有找不到可加入黑名單的食物"),
)

BATCH_REMOVE_SUMMARY = "批次移出推薦黑名單"
BATCH_REMOVE_DESC = f"""
一次把多個食物從黑名單移除（1～{RECOMMEND_BLOCKLIST_BATCH_MAX} 個，重複的 ID 自動去除）。
使用 POST 而非 DELETE，因為 DELETE 帶請求本文在部分代理與客戶端不被支援。

不在黑名單內的食物直接略過，不報錯（冪等）；`affected_count` 只計實際移除的筆數。

{_MODULE_NOTE}
"""
BATCH_REMOVE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

REMOVE_SUMMARY = "移出推薦黑名單"
REMOVE_DESC = f"""
把食物從黑名單移除，之後的推薦可能再次出現它。食物不在黑名單內時回 404。

{_MODULE_NOTE}
"""
REMOVE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="此食物不在推薦黑名單內"),
)
