# app/api/v1/docs/user_doc.py
from app.api.v1.docs.base_doc import AUTH_ERROR_401, NOT_FOUND_ERROR_404, make_error_response

# 共用錯誤 (401 未登入)
USER_RESPONSES = AUTH_ERROR_401

# ==========================================
#  Register API (公開)
# ==========================================
REGISTER_SUMMARY = "[一般] 使用者註冊"
REGISTER_DESC = """
## 功能說明
開放給外部使用者的註冊接口。註冊成功後，帳號預設為啟用狀態，並賦予 `user` (一般會員) 權限。

## 限制條件
1. **Username**: 必須唯一。
2. **Email**: 必須唯一且符合格式。

## 錯誤代碼說明
- **409 Conflict**: 使用者名稱或 Email 已經被註冊。
- **500 Internal Server Error**: 系統缺少預設角色設定 (請聯繫管理員)。
"""
REGISTER_RESPONSES = {
    409: make_error_response(409, "此 Email 已經被註冊", "資源衝突 (Conflict)"),
    500: make_error_response(500, "系統錯誤：找不到預設角色設定", "系統錯誤")
}

# ==========================================
#  Profile API (個人檔案)
# ==========================================
GET_ME_SUMMARY = "[個人] 取得我的完整資料"
GET_ME_DESC = """
## 功能說明
取得當前登入使用者的詳細資訊。
除了基礎的帳號資料 (Email, Username) 外，也會一併回傳：
- **Profile**: 暱稱、大頭貼、自我介紹等擴充個資。
- **Role**: 目前的角色權限 (如 user, admin)。

## 適用情境
- 前端 App 的「個人中心」頁面初始化。
- 登入後獲取使用者全貌以寫入 Global State。
"""

UPDATE_ME_SUMMARY = "[個人] 更新我的個人檔案"
UPDATE_ME_DESC = """
## 功能說明
修改使用者的個人擴充資訊 (UserProfile)。

## 可修改欄位
- **nickname**: 暱稱
- **gender**: 性別 (M/F/O)
- **birthday**: 生日 (YYYY-MM-DD)
- **purpose**: 自我介紹 / 使用目的
- **avatar_url**: 大頭貼連結 (通常需搭配檔案上傳 API 使用)

## 注意事項
- 此接口**不會**修改 `email`, `username` 或 `password` 等核心登入資料。
"""

# ==========================================
#  Module Self-Service (模組廣場)
# ==========================================
MODULES_SUMMARY = "[個人] 查看模組廣場與狀態"
MODULES_DESC = """
## 功能說明
列出系統目前開放的所有功能模組，並標示使用者當前的申請狀態。

## 回傳欄位重點
- **current_status**: 針對該模組，我目前的狀態。
    - `none`: 尚未申請 (顯示「立即申請」按鈕)。
    - `pending`: 申請審核中 (顯示「審核中」標籤，不可重複申請)。
    - `active`: 已開通 (顯示「進入功能」按鈕)。
    - `rejected`: 申請被拒 (可允許使用者重新申請)。
"""

APPLY_SUMMARY = "[個人] 申請開通模組"
APPLY_DESC = """
## 功能說明
對指定的模組代碼 (例如: `diet`, `fitness`) 提出使用申請。

## 邏輯處理
1. **新申請**：建立一筆狀態為 `pending` 的授權紀錄。
2. **已擁有**：若已經是 `active`，直接回傳成功訊息。
3. **被拒絕後重試**：若先前被 `rejected`，此操作會將狀態重置為 `pending` (重新送審)。
4. **審核中**：若已在 `pending` 狀態，則提示使用者耐心等候。
"""
APPLY_RESPONSES = USER_RESPONSES | NOT_FOUND_ERROR_404
