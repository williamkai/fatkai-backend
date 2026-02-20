# app/api/v1/docs/admin_doc.py
from app.api.v1.docs.base_doc import NOT_FOUND_ERROR_404, PERMISSION_ERROR_403

# 共用錯誤 (Admin API 都需要 403)
ADMIN_RESPONSES = PERMISSION_ERROR_403 | NOT_FOUND_ERROR_404

# =========================================
# 系統模組管理 (System Modules)
# =========================================
MODULES_SUMMARY = "[Admin] 取得所有系統模組列表"
MODULES_DESC = """
## 功能說明
列出系統中所有的功能模組 (包含啟用與停用狀態的模組)。
此清單用於後台管理，讓管理員總覽目前系統支援的功能。
"""

MODULE_CREATE_SUMMARY = "[Admin] 建立系統模組"
MODULE_CREATE_DESC = """
## 功能說明
用於初始化或擴充系統功能時，註冊新的模組代碼。
例如：開發了新的「睡眠追蹤」功能，可在此建立 `code: sleep_tracker`。

## 限制
- `code` 必須是全域唯一的，不可重複建立。
"""

MODULE_UPDATE_SUMMARY = "[Admin] 修改系統模組"
MODULE_UPDATE_DESC = """
## 功能說明
更新特定系統模組的顯示資訊或全域啟用狀態。

## 注意事項
- **全域停用**：一旦停用(`is_active: false`)，即使使用者擁有 `active` 的授權，依然會被權限守門員阻擋。
適用於模組維修或下架情境。

"""

MODULE_DELETE_SUMMARY = "[Admin] 刪除系統模組"
MODULE_DELETE_DESC = """
## 功能說明
徹底刪除系統模組。

## ⚠️ 危險操作警告
刪除模組會觸發資料庫的 Cascade Delete，**連帶刪除所有使用者的授權紀錄**。請謹慎操作。
"""

# =========================================
# 使用者授權管理 (User Access)
# =========================================
USER_ACCESS_SUMMARY = "[Admin] 查詢特定使用者的模組權限"
USER_ACCESS_DESC = """
## 功能說明
列出指定 `user_id` 的所有模組申請與授權紀錄。
通常用於後台的「使用者詳情頁」，讓管理員查看該用戶目前擁有哪些功能。
"""

GRANT_SUMMARY = "[Admin] 開通使用者模組權限"
GRANT_DESC = """
## 功能說明
管理員手動為使用者開通特定模組的存取權限。

## 邏輯處理
1. 若使用者無紀錄：自動建立一筆 `status: active` 的授權。
2. 若使用者處於 `pending` 或 `rejected`：將狀態更新為 `active`。
3. 若使用者已是 `active`：直接回傳成功，不重複處理。
"""

REVOKE_SUMMARY = "[Admin] 撤銷/停用使用者權限"
REVOKE_DESC = """
## 功能說明
管理員手動撤銷或封鎖使用者對特定模組的使用權。

## 邏輯處理
- 找到對應的授權紀錄，將 `status` 改為 `rejected`。
- 自動加上備註 `admin_note: 管理員手動撤銷`。
- 若該用戶原本就沒有申請過該模組，將回傳 `404 Not Found`。
"""

ACCESS_LOGS_SUMMARY = "[Admin] 搜尋模組授權紀錄 (綜合列表)"
ACCESS_LOGS_DESC = """
## 功能說明
後台專用的「全能查詢接口」，支援多維度過濾與分頁，方便管理員進行稽核與審查。

## 常用情境應用
- **待審核任務**：設定 `status='pending'` 查詢所有等待審核的申請名單。
- **模組使用統計**：設定 `module_code='diet'` 查詢飲食模組的所有開通使用者。
- **客服稽核查詢**：設定 `keyword='用戶信箱'` 查詢特定用戶的全部權限狀態。
"""


# =========================================
# 使用者管理 (User Management)
# =========================================
GET_USERS_SUMMARY = "[Admin] 取得使用者列表"
GET_USERS_DESC = """
## 功能說明
取得系統內所有註冊使用者的列表。支援分頁查詢。

## 參數說明
- **page**: 頁碼 (預設 1)。
- **size**: 每頁筆數 (預設 20, 最大 100)。
"""

UPDATE_STATUS_SUMMARY = "[Admin] 修改使用者狀態"
UPDATE_STATUS_DESC = """
## 功能說明
針對特定使用者進行狀態變更。

## 可修改欄位
- **is_active**: `true` (啟用) / `false` (停用/黑名單)。
- **role_id**: 變更使用者角色權限 (例如升級為管理員)。
"""
