# app/api/v1/docs/auth_doc.py
from app.api.v1.docs.base_doc import AUTH_ERROR_401, make_error_response

# --- Login API 文檔 ---

LOGIN_SUMMARY = "[公開] 使用者登入"

LOGIN_DESC = """
## 功能說明
使用帳號 (Username) 與密碼 (Password) 獲取 JWT 存取憑證。

## 回傳內容
- **access_token**: 用於後續 API 請求的 Bearer Token (短效期)。
- **refresh_token**: 用於刷新 Access Token (長效期)。
"""

# 使用 | 運算子合併字典 (Python 3.9+)
LOGIN_RESPONSES = (
    AUTH_ERROR_401 |  # 直接引用標準 401
    {
        422: {
            "description": "資料格式錯誤 (Validation Error)"
        },
        # 如果有特殊的 400 錯誤，可以用工廠做
        400: make_error_response(400, "帳號被鎖定")
    }
)

# --- Get Me API 文檔 ---

ME_SUMMARY = "[權限] 取得當前用戶資訊"

ME_DESC = """
## 功能說明
解析 Header 中的 Bearer Token，回傳該 Token 所屬的使用者詳細資料。
"""

# 這裡可以直接組合多個標準錯誤
ME_RESPONSES = AUTH_ERROR_401


# app/api/v1/docs/auth_doc.py

# ... (保留 LOGIN, ME 相關)

REFRESH_SUMMARY = "[公開] 換發憑證"
REFRESH_DESC = """
## 功能說明
使用有效的 **Refresh Token** 來換取新的 Access Token 與 Refresh Token。
這用於當 Access Token 過期時，在背景自動延長使用者登入狀態。

## 注意事項
- 必須在 Refresh Token 過期前使用。
- 若 Refresh Token 也過期，則必須重新登入。
"""
REFRESH_RESPONSES = AUTH_ERROR_401 # 共用 401 錯誤
