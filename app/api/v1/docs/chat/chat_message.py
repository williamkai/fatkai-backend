from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import AccessDeniedError, NotFoundError

# =========================================
#  List Messages API
# =========================================
LIST_SUMMARY = "取得聊天室歷史訊息（cursor 分頁）"
LIST_DESC = """
## 功能說明
Cursor-based 分頁，適合即時聊天室的無限捲動載入模式（非傳統頁碼分頁）：
- 不帶 `before_id`：回傳最新一批（依 id 由新到舊排序）。
- 帶 `before_id`：回傳該則訊息之前（更舊）的一批，用於往上捲動載入更早的訊息。

單次最多 100 筆。已刪除訊息仍保留在原本位置，`is_deleted=true` 且 `content` 為 `null`。

## 權限
必須已是此房間成員（曾成功連線過 WebSocket），被封鎖的成員無法查詢。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到房間": "找不到該聊天室"})
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"尚未加入": "您尚未加入此聊天室"}),
)
