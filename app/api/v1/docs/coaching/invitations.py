from typing import Any, cast

from app.api.v1.docs.coaching._shared import (
    BASE_RESPONSES,
    COACH_BASE_RESPONSES,
    CONFLICT_RESPONSES,
    MAINTENANCE_RESPONSES,
    NOT_FOUND_RESPONSES,
    TOKEN_RESPONSES,
)

# =========================================
#  Create Invitation
# =========================================
CREATE_SUMMARY = "教練建立私人邀請"
CREATE_DESC = """
## 功能說明
教練建立一份單次使用、7 天有效、不指定收件人的私人邀請。回應的 `token` **只出現這一次**
（資料庫只存雜湊），遺失請撤銷後重建。
每位教練同時最多 20 份待接受的邀請，超過回 409，請先撤銷不需要的邀請。

## 分享方式
前端將 token 放在 URL fragment（`#tk=...`）分享，不要放進 query；學員登入後再以 body 送到
`POST /coaching/invitations/preview`、`POST /coaching/invitations/accept`。連結被轉傳時，
第一位同意的人成立關係。

## 模組權限
須持有 **FITNESS_COACHING** 模組（管理員免檢）。維護中回 503。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | MAINTENANCE_RESPONSES | CONFLICT_RESPONSES
)

# =========================================
#  List Invitations
# =========================================
LIST_SUMMARY = "列出我發出的邀請"
LIST_DESC = """
## 功能說明
分頁列出本人發出的邀請（預設每頁 20、最多 100），可依 `status` 篩選。
狀態由欄位推導：已接受 → 已撤銷 → 已到期 → 待接受；回應不含原 token。

## 權限
正常登入即可，不要求教練模組（教練模組被撤銷後仍可查看與撤銷自己的邀請）。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES)

# =========================================
#  Revoke Invitation
# =========================================
REVOKE_SUMMARY = "撤銷我發出的邀請"
REVOKE_DESC = """
## 功能說明
撤銷本人尚未被接受的邀請；重複撤銷回原狀態（冪等）。邀請已被接受時回 409，請改為解除關係。
別人的邀請一律視為不存在（404）。
"""
REVOKE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | NOT_FOUND_RESPONSES | CONFLICT_RESPONSES
)

# =========================================
#  Preview Invitation
# =========================================
PREVIEW_SUMMARY = "預覽邀請與同意內容"
PREVIEW_DESC = """
## 功能說明
學員登入後以 body 送出 token，取得教練的最少辨識資訊、到期時間與同意內容（`consent_version`、
`consent_items`）。不消耗邀請；預覽成功不代表接受時仍有效。

## 同意內容
同意文案會明確說明：教練可看到你**全部**訓練紀錄歷史（含綁定前）以及標題與備註，
看不到體態、飲食與私人筆記。

## 權限
正常登入即可，學員不需任何教練模組。教練模組維護中回 503。
"""
PREVIEW_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], TOKEN_RESPONSES)

# =========================================
#  Accept Invitation
# =========================================
ACCEPT_SUMMARY = "同意並接受邀請"
ACCEPT_DESC = """
## 功能說明
學員帶 token 與預覽時看到的 `consent_version` 接受邀請；沒有教練第二次確認，成功即成立關係並消耗邀請。
接受時會重新檢查：邀請有效、教練帳號與教練模組當下仍有資格、不是自己、同意版本一致。

## 重送與衝突
- 同一人重送已成功的接受：回原關係目前狀態（不復活已解除的關係）。
- 另一人使用已被用掉的 token：404（不揭露接受者）。
- 同一位教練已與你有有效關係：409，邀請保持未消耗。

## 權限
正常登入即可，學員不需任何教練模組。教練模組維護中回 503。
"""
ACCEPT_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], TOKEN_RESPONSES)
