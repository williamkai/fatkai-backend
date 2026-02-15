# app/api/v1/docs/user_doc.py
from app.api.v1.docs.base_doc import make_error_response

# --- Register API 文檔 ---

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
    409: make_error_response(
        409,
        message="此 Email 已經被註冊",
        description="資源衝突 (Conflict)"
    ),
    500: make_error_response(
        500,
        message="系統錯誤：找不到預設角色設定",
        description="系統錯誤"
    )
}