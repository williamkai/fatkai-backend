from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, BusinessError, ConflictError, NotFoundError, RateLimitError

# =========================================
#  List API
# =========================================
LIST_SUMMARY = "取得聊天室列表"
LIST_DESC = """
## 功能說明
分頁取得所有聊天室（公開與非公開皆列出），非公開房間僅顯示名稱與人數，實際訊息需密碼才能進入。

## 欄位說明
- `member_count`：累計加入過的成員數（資料庫統計，穩定值）。
- `online_count`：目前在線人數，來自 Redis 即時計數器，非持久資料，重啟或連線異常斷開時可能有些微誤差。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401 | VALIDATION_ERROR_422,
)


# =========================================
#  Detail API
# =========================================
DETAIL_SUMMARY = "取得單一聊天室詳情（含目前登入者的會員狀態）"
DETAIL_DESC = """
## 功能說明
進入聊天室前查詢：房間資訊、目前登入者是否已是成員、若是則回傳目前的顯示名稱。

## 用途
前端據此決定要顯示「輸入密碼加入」或「直接進入」，並判斷是否需要提示設定暱稱。
進房前仍可查看 `online_count`；`online_user_ids` 只對有效成員、房主或 Admin 顯示，
尚未加入或已被封鎖者會收到空清單。
"""
DETAIL_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到房間": "找不到該聊天室"}),
)


# =========================================
#  Create API
# =========================================
CREATE_SUMMARY = "建立聊天室"
CREATE_DESC = """
## 功能說明
建立一個新聊天室，建立者即為房主。非公開房間必須設定密碼。

## 權限
需要 `CHAT`（聊天室建立）模組權限，未開通會回 403；瀏覽/加入既有聊天室不受此限制。
房主不受自己房間的密碼與封鎖規則約束，之後連線一律直接放行。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | PERMISSION_ERROR_403
    | VALIDATION_ERROR_422
    | doc_from_exc(RateLimitError, description="建立次數超過限制"),
)


# =========================================
#  Update API
# =========================================
UPDATE_SUMMARY = "修改房間設定（名稱／密碼）"
UPDATE_DESC = """
## 功能說明
修改房間名稱或加入密碼，僅房主（或管理員）可執行。PATCH 語意，未帶的欄位不變動。

## 限制
- 公開房間不可設定密碼；若要讓非公開房間改為公開，需另外調整（目前僅開放名稱／密碼）。
- 修改後不會即時廣播給房間內正在連線的其他人，需重新整理頁面才會看到新名稱。
- `name`／`password` 皆不可明確傳 `null`（回 422）；不修改該欄位請直接省略該欄位。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到房間": "找不到該聊天室"})
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"非房主": "僅房主可修改房間設定"})
    | doc_from_exc(BusinessError, description="業務規則錯誤", examples={"公開房間設密碼": "公開房間不需要設定密碼"}),
)


# =========================================
#  Delete API
# =========================================
DELETE_SUMMARY = "刪除聊天室"
DELETE_DESC = """
## 功能說明
軟刪除聊天室，僅房主或管理員可執行。刪除後會強制中斷房間內所有現存連線。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到房間": "找不到該聊天室"})
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"非房主": "僅房主可刪除此聊天室"}),
)


# =========================================
#  Set Display Name API
# =========================================
SET_DISPLAY_NAME_SUMMARY = "設定／變更自己在此房間的顯示名稱"
SET_DISPLAY_NAME_DESC = """
## 功能說明
設定或變更目前登入者在這個聊天室內的顯示名稱。名稱在同一房間內須唯一，且未設定前無法發言。

## 權限
必須已是此房間成員（曾成功連線過 WebSocket）；被封鎖的成員無法設定。
"""
SET_DISPLAY_NAME_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"尚未加入": "您尚未加入此聊天室"})
    | doc_from_exc(NotFoundError, description="聊天室不存在或已刪除", examples={"聊天室已刪除": "找不到該聊天室"})
    | doc_from_exc(ConflictError, description="名稱衝突", examples={"名稱重複": "這個名稱已經有人在用，請換一個"}),
)


# =========================================
#  Kick API
# =========================================
KICK_SUMMARY = "將成員移出聊天室"
KICK_DESC = """
## 功能說明
房主（或管理員）將指定成員移出聊天室，並強制中斷其現有連線。被移除者之後無法憑密碼重新加入，
除非房主透過解除封鎖 API（`POST /{room_id}/members/{user_id}/unban`）清除其 `banned_at`。

## 限制
- 無法移除房主本人。
- 無法移除管理員（`role=admin`）。
"""
KICK_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"非成員": "該使用者不是此聊天室成員", "找不到房間": "找不到該聊天室"},
    )
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "非房主": "僅房主可移除成員",
            "移除房主": "無法移除房主",
            "移除管理員": "無法將管理員移出聊天室",
        },
    )
    | doc_from_exc(ConflictError, description="狀態衝突", examples={"已被封鎖": "該成員已被封鎖"}),
)


# =========================================
#  List Members API
# =========================================
LIST_MEMBERS_SUMMARY = "取得聊天室成員清單"
LIST_MEMBERS_DESC = """
## 功能說明
列出此聊天室的成員（分頁：`page` 預設 1、`per_page` 預設 20、最大 100）。房主（或管理員）會看到全部成員，
包含已被封鎖的成員（排在未封鎖成員之後）；一般成員只看得到未被封鎖的成員，`total` 也不含已封鎖成員。
排序固定為「未封鎖優先、加入時間、ID」，翻頁時不會重複或遺漏。

## 權限
一般成員必須自己也是未封鎖的成員才可查詢（需先透過 WebSocket 建立成員資格）。
"""
LIST_MEMBERS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到房間": "找不到該聊天室"})
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"尚未加入": "您尚未加入此聊天室"}),
)


# =========================================
#  Unban API
# =========================================
UNBAN_SUMMARY = "解除成員的封鎖"
UNBAN_DESC = """
## 功能說明
房主（或管理員）解除指定成員的封鎖狀態，解除後對方可重新以密碼加入此聊天室。
"""
UNBAN_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"非成員": "該使用者不是此聊天室成員"})
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"非房主": "僅房主可解除封鎖"})
    | doc_from_exc(ConflictError, description="狀態衝突", examples={"未被封鎖": "該成員未被封鎖"}),
)
