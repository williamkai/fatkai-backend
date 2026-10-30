from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.date_invite._shared import BASE_RESPONSES, BUSINESS_ERROR_RESPONSES, NOT_FOUND_RESPONSES
from app.core.exceptions.types import NotFoundError

# =========================================
#  Create API
# =========================================
CREATE_SUMMARY = "建立約會邀請任務"
CREATE_DESC = """
## 功能說明
建立一場約會邀請任務，並同時指定候選地點清單；候選地點須全部來自本人地點庫（`locations[].location_id`），
否則回傳 404。任務建立後狀態一律為 `open`。

## 時間欄位
- **`available_start_at`** / **`available_end_at`**：可赴約時間區間，供訪客在此區間內複選日期＋時段；
  `available_end_at` 必須晚於 `available_start_at`。三個時間欄位都須含時區；訪客選日期及 Host 定案以台北曆日判斷。
- **`expires_at`**：邀請連結有效期限，必須晚於現在時間；超過此時間後，尚未定案（open）的邀請之回覆與表單視為過期
  （訪客端顯示 `expired` 畫面）。已定案（finalized）後的 RSVP 不受 `expires_at` 限制，僅以定案日期是否已過判斷。

## 候選地點
建立後仍可透過 `POST /date-invites/{invite_id}/locations` 新增、
`DELETE /date-invites/{invite_id}/locations/{invite_location_id}` 移除候選地點；
既有候選地點的客製化文案／顯示順序可透過 `PATCH /date-invites/{invite_id}/locations` 修改。
以上皆僅 `status=open` 時可用。

## 風格
- **`style`**：任務風格（`normal`／`cute`…），前端依此決定訪客端表單頁面的呈現方式與流程，預設 `normal`。
- **`style_extra`**：風格專屬的額外參數，結構依 `style` 而定，非該風格所需時可省略或傳 `null`。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="候選地點不存在或不屬於本人"),
)


# =========================================
#  List API
# =========================================
LIST_SUMMARY = "約會邀請任務列表"
LIST_DESC = """
## 功能說明
取得目前使用者建立的約會邀請任務列表，支援分頁。回應為精簡版，不含候選地點與受邀者清單，
詳情請用 `GET /date-invites/{invite_id}`。

## 分頁機制
預設每頁 20 筆 (`per_page`)，上限 100 筆。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Get API
# =========================================
GET_SUMMARY = "約會邀請任務詳情"
GET_DESC = """
## 功能說明
取得單一約會邀請任務的完整內容，包含候選地點清單（`locations`，含各自的 `is_finalized` 標記）
與受邀者清單（`guests`，含各自 `token`）。
"""
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], NOT_FOUND_RESPONSES)


# =========================================
#  Update API
# =========================================
UPDATE_SUMMARY = "編輯約會邀請任務（僅 open 狀態可用）"
UPDATE_DESC = """
## 功能說明
編輯任務標題、可赴約時間區間、邀請連結有效期限或風格參數；不含候選地點。
若任務仍為 `open`，可用 `POST /date-invites/{invite_id}/locations` 新增候選地點、
`DELETE /date-invites/{invite_id}/locations/{invite_location_id}` 移除候選地點，
或用 `PATCH /date-invites/{invite_id}/locations` 修改客製化文案與顯示順序。

## 風格
`style` 不可傳 `null`；`style_extra` 可傳 `null` 以清空風格專屬參數。

## 限制
僅 `status=open` 時可編輯；已定案（`status=finalized`）的任務行程已定，修改會回傳 400（違反業務規則）。
時間欄位須含時區；修改可赴約區間時，即使只傳其中一端，最終 `available_end_at` 仍須晚於 `available_start_at`。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BUSINESS_ERROR_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Batch Update Invite Locations API
# =========================================
UPDATE_LOCATIONS_SUMMARY = "批次修改候選地點的客製化文案／顯示順序（僅 open 狀態可用）"
UPDATE_LOCATIONS_DESC = """
## 功能說明
批次修改任務底下**既有**候選地點的 `custom_message`（客製化文案）與／或整份候選地點的顯示順序。
不可更換某一筆既有候選地點所綁定的地點庫項目本身；如需增減候選地點，請改用
`POST`／`DELETE /date-invites/{invite_id}/locations`。

## 欄位說明
- **`locations`**（選填）：只需帶有變動文案的那幾筆 `{invite_location_id, custom_message}`；
  `custom_message` 可傳 `null` 清空。
- **`order`**（選填）：此任務底下**全部**候選地點 id 依新順序排列的清單；因為顯示順序是整份清單的相對關係，
  只傳部分或缺漏、重複皆會回傳 400。
- `locations` 與 `order` 至少要提供一項，兩者可同時提供（一次呼叫同時改文案跟順序）。

## 限制
- `locations[].invite_location_id` 須屬於 `invite_id` 這筆任務，否則回傳 404。
- 僅 `status=open` 時可編輯；已定案（`status=finalized`）的任務地點資訊已定，修改會回傳 400（違反業務規則）。
"""
UPDATE_LOCATIONS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BUSINESS_ERROR_RESPONSES | NOT_FOUND_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Add Invite Location API
# =========================================
ADD_LOCATION_SUMMARY = "新增候選地點（僅 open 狀態可用）"
ADD_LOCATION_DESC = """
## 功能說明
為任務新增一筆候選地點，`location_id` 須為本人地點庫裡的項目，否則回傳 404。

## 限制
- 僅 `status=open` 時可用；已定案（`status=finalized`）的任務地點資訊已定，會回傳 400（違反業務規則）。
- 同一個地點庫項目不可在同一任務底下重複新增為候選地點，會回傳 400。
- 新增的候選地點會排在既有清單最後（顯示順序），如需調整順序請改用
  `PATCH /date-invites/{invite_id}/locations` 的 `order` 欄位。
"""
ADD_LOCATION_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BUSINESS_ERROR_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="地點不存在或不屬於本人"),
)


# =========================================
#  Remove Invite Location API
# =========================================
REMOVE_LOCATION_SUMMARY = "移除候選地點（僅 open 狀態可用）"
REMOVE_LOCATION_DESC = """
## 功能說明
移除任務底下的一筆候選地點。

## 限制
- 僅 `status=open` 時可用；已定案（`status=finalized`）的任務地點資訊已定，會回傳 400（違反業務規則）。
- `invite_location_id` 須屬於 `invite_id` 這筆任務，否則回傳 404。
- 任務至少需保留一筆候選地點，移除後若會歸零則回傳 400。
- 已有訪客選擇此地點時不可移除（避免悄悄清空訪客已送出的回覆），會回傳 400；
  host 應先請訪客改選其他地點，或等對方尚未填寫時再移除。
"""
REMOVE_LOCATION_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BUSINESS_ERROR_RESPONSES | NOT_FOUND_RESPONSES
)


# =========================================
#  Delete API
# =========================================
DELETE_SUMMARY = "軟刪除約會邀請任務"
DELETE_DESC = """
## 功能說明
軟刪除約會邀請任務（設定 `deleted_at`，不會從資料庫實際移除）。刪除後，所有受邀者的邀請連結一律失效。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], NOT_FOUND_RESPONSES)


# =========================================
#  Add Guest API
# =========================================
ADD_GUEST_SUMMARY = "新增受邀者，取得其專屬 token"
ADD_GUEST_DESC = """
## 功能說明
為任務新增一位受邀者，後端會產生其專屬 `token`（隨機字串）。host 需自行複製 `token` 組成邀請連結，
建議放在前端網址的 fragment（例如 `/invite#tk=<token>`），fragment 不會送到伺服器；
訪客端呼叫 API 時以 `X-Guest-Token` header 帶入。系統本身不寄送通知。

## 欄位說明
- **`guest_label`**：host 自行備註是哪位朋友，訪客端不會看到此欄位。

## 有效期限
訪客 token 沿用所屬任務的 `expires_at`，本 API 不單獨設定。
"""
ADD_GUEST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], NOT_FOUND_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Remove Guest API
# =========================================
REMOVE_GUEST_SUMMARY = "移除受邀者連結"
REMOVE_GUEST_DESC = """
## 功能說明
移除任務底下的一位受邀者；移除後其 `token` 立即失效，無法再開啟訪客頁面。

## 權限
`invite_id` 與 `guest_id` 皆須屬於同一筆任務，否則回傳 404。

## 定案後限制
任務定案（`finalized`）後，已回覆（`responded`）或已確認（`confirmed`）的受邀者不可移除，回傳 400。
"""
REMOVE_GUEST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BUSINESS_ERROR_RESPONSES
)


# =========================================
#  Finalize API
# =========================================
FINALIZE_SUMMARY = "定案地點與日期時段"
FINALIZE_DESC = """
## 功能說明
host 綜合所有訪客回覆後，決定最終地點（`location_id`，對應候選地點清單裡的 `id`）與日期時段，
一次性將任務轉為 `finalized`。定案後任務**不可**再編輯（見 `PATCH /date-invites/{invite_id}`），也**不可**重新定案。

## 定案規則
- `location_id` 須為此任務候選地點清單裡的項目 (`date_invite_locations.id`)，否則回傳 404。
- `finalized_date` 須落在任務的可赴約時間區間 (`available_start_at` ～ `available_end_at`) 內，否則回傳 400。
- `finalized_date` 不可早於台北時區（Asia/Taipei）的今天，否則回傳 400。

## 自動確認出席
定案時，凡回覆狀態為 `responded` 且其選擇的地點與時段皆與本次定案結果一致的受邀者，
系統會自動將其狀態轉為 `confirmed`；其餘受邀者維持原狀態，需自行透過訪客端的確認出席畫面決定是否出席。
"""
FINALIZE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BUSINESS_ERROR_RESPONSES | VALIDATION_ERROR_422
)
