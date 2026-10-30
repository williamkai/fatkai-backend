from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import AccessDeniedError, BusinessError, NotFoundError, RateLimitError

# =========================================
#  List API
# =========================================
LIST_SUMMARY = "取得筆記留言列表（免登入）"
LIST_DESC = """
## 功能說明
取得某篇公開筆記下的留言，支援分頁。僅 `visibility=public` 的筆記開放留言與瀏覽，
私人筆記一律視為不存在（404）。

## 回覆結構
- 每一頁回傳的是**頂層留言**（分頁計數對象），每則頂層留言底下的 `replies` 會一併回傳，
  不佔用分頁筆數，也不支援回覆的回覆（僅一層）。

## 已刪除留言
- 已刪除的留言（含頂層留言與回覆）仍會保留在原本的串位置，`is_deleted=true` 且 `content` 為 `null`；
  這樣設計是為了避免頂層留言被刪除後，其下尚未刪除的回覆跟著從列表消失。

## 權限
- **免登入**。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到筆記": "找不到該筆記，或該筆記尚未公開"})
    | doc_from_exc(RateLimitError, description="讀取次數超過限制"),
)


# =========================================
#  Mine API
# =========================================
MINE_SUMMARY = "取得自己在這篇筆記下的留言 id 清單"
MINE_DESC = """
## 功能說明
回傳目前登入者在這篇筆記下留過的留言 id（頂層留言與回覆皆含，已刪除排除），
不區分該留言是否設為匿名。

## 用途
- `author_uuid` 匿名時固定為 `null`，前端無法用它判斷「這是不是我自己（匿名）留的」。
- 前端可拿這支 API 回傳的 id 清單，跟 `GET /notes/{note_id}/comments` 的結果比對，
  決定要不要顯示編輯／刪除按鈕，即使該留言是自己設為匿名的也能正確判斷。

## 權限
- 不存在或非公開的 `note_id` 不會回 404，直接回空陣列（該情況下本來就不可能有留言）。
"""
MINE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401 | VALIDATION_ERROR_422,
)


# =========================================
#  Create API
# =========================================
CREATE_SUMMARY = "新增留言"
CREATE_DESC = """
## 功能說明
在某篇公開筆記下新增留言，可以是頂層留言，也可以是對某則頂層留言的回覆。

## 回覆規則
- `parent_comment_id` 留空代表建立頂層留言。
- 若指定 `parent_comment_id`，該留言必須是**同一篇筆記下的頂層留言**；
  指向一則回覆（巢狀）會直接回 400，不會自動轉掛到其他留言。

## 匿名 (`is_anonymous`)
- 系統一律記錄真實 `user_id`，僅在回應中依 `is_anonymous` 決定是否附上 `author_uuid`／`author_nickname`。
- 匿名留言的 `author_uuid`、`author_nickname` 固定為 `null`；若要判斷「這是不是我自己留的（含匿名）」，
  請改用 `GET /notes/{note_id}/comments/mine`，不要依賴 `author_uuid`。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到筆記": "找不到該筆記，或該筆記尚未公開", "回覆對象不存在": "回覆對象不存在"},
    )
    | doc_from_exc(
        BusinessError,
        description="業務規則錯誤",
        examples={
            "回覆對象跨筆記": "回覆對象須與留言屬於同一篇筆記",
            "巢狀回覆": "不支援巢狀回覆，請回覆至原留言",
            "回覆已達上限": "此留言的回覆已達上限（200 則）",
        },
    )
    | doc_from_exc(RateLimitError, description="留言次數超過限制"),
)


# =========================================
#  Update API
# =========================================
UPDATE_SUMMARY = "修改留言內容"
UPDATE_DESC = """
## 功能說明
修改一則留言的內容，僅留言本人可修改。不可變更 `is_anonymous` 或 `parent_comment_id`
（回覆對象與匿名狀態於建立當下即固定）。已刪除的留言無法修改。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到留言": "找不到該留言"})
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"無法修改": "無權操作此留言"})
    | doc_from_exc(RateLimitError, description="留言次數超過限制"),
)


# =========================================
#  Delete API
# =========================================
DELETE_SUMMARY = "刪除留言"
DELETE_DESC = """
## 功能說明
軟刪除一則留言；留言本人、該筆記作者、或 admin 皆可刪除（筆記作者／admin 可代刪他人在自己筆記下的留言，
比照聊天室房主／admin 代刪訊息的設計）。刪除後該留言仍保留在原本的串位置（`GET` 列表中 `is_deleted=true`、
`content=null`），不會連動刪除其下回覆，回覆也不會受影響。已刪除的頂層留言無法再被回覆。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到留言": "找不到該留言"})
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"無法刪除": "無權操作此留言"})
    | doc_from_exc(RateLimitError, description="留言次數超過限制"),
)
