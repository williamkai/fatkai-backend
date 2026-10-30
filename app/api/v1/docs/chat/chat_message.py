from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import AccessDeniedError, BusinessError, NotFoundError, RateLimitError
from app.features.chat.constants import CHAT_MESSAGE_EDIT_WINDOW_MINUTES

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


# =========================================
#  Update Message API
# =========================================
UPDATE_SUMMARY = "修改訊息內容"
UPDATE_DESC = f"""
## 功能說明
修改一則訊息的內容，僅發送者本人可修改，且必須在發送後 {CHAT_MESSAGE_EDIT_WINDOW_MINUTES} 分鐘內。
超過時間窗會回 400，房主／管理員也無法代為編輯（只能刪除）。已刪除的訊息無法修改。

## 即時推播
成功後透過既有 WS 頻道廣播 `message_updated` 事件，data 為完整 `ChatMessageRead`。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到訊息": "找不到該訊息", "找不到房間": "找不到該聊天室"},
    )
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={"非本人": "無權編輯此訊息", "尚未加入或已被封鎖": "您尚未加入此聊天室"},
    )
    | doc_from_exc(
        BusinessError,
        description="業務規則錯誤",
        examples={"超過編輯時限": f"僅能在發送後 {CHAT_MESSAGE_EDIT_WINDOW_MINUTES} 分鐘內編輯訊息"},
    )
    | doc_from_exc(RateLimitError, description="操作次數超過限制"),
)


# =========================================
#  Delete Message API
# =========================================
DELETE_SUMMARY = "刪除訊息"
DELETE_DESC = """
## 功能說明
軟刪除一則訊息，發送者本人可刪除，房主／管理員可代為刪除不當發言；兩者皆不受時間限制。
刪除後該訊息仍保留在原本的串位置，`GET` 列表中 `is_deleted=true`、`content=null`。

## 即時推播
成功後透過既有 WS 頻道廣播 `message_deleted` 事件，data 為局部異動內容 `ChatMessagePatch`。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到訊息": "找不到該訊息", "找不到房間": "找不到該聊天室"},
    )
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={"無法刪除": "無權刪除此訊息", "尚未加入或已被封鎖": "您尚未加入此聊天室"},
    )
    | doc_from_exc(RateLimitError, description="操作次數超過限制"),
)
