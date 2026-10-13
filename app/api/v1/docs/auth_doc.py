from typing import Any, cast

from app.api.v1.docs.base_doc import EXTERNAL_SERVICE_ERROR_500, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import (
    AuthenticationError,
    ConflictError,
    ExternalServiceError,
    GoogleOAuthUnavailableError,
    LogoutRevocationError,
    RateLimitError,
    RoleMissingError,
    TurnstileVerificationError,
)

LOGIN_SUMMARY = "[公開] 使用者登入"
LOGIN_DESC = """
## 功能說明
使用帳號與密碼登入。成功後會設定 HttpOnly access／refresh Cookie；JSON 僅回傳使用者 Session 資訊，不含 JWT。
"""
LOGIN_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        AuthenticationError,
        description="登入失敗（帳號密碼錯誤或已被停用）",
        examples={"密碼錯誤": "帳號或密碼錯誤", "帳號停用": "帳號已被停用"},
    )
    | doc_from_exc(
        TurnstileVerificationError,
        description="人機驗證失敗",
        examples={"缺少權杖": "缺少人機驗證權杖", "驗證失敗": "人機驗證失敗，請重新驗證"},
    )
    | EXTERNAL_SERVICE_ERROR_500
    | doc_from_exc(RateLimitError, description="登入嘗試次數超過限制"),
)

REFRESH_SUMMARY = "[公開] 換發憑證"
REFRESH_DESC = """
## 功能說明
只使用 HttpOnly `refresh_token` Cookie 換發完整 Cookie Session。請求 body 不得攜帶 token，回應 JSON 也不含 JWT。
"""
REFRESH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(
        AuthenticationError,
        description="換發失敗（缺少、過期或無效的 refresh Cookie，或帳號異常）",
        examples={"缺少 Cookie": "缺少 refresh_token Cookie", "帳號停用": "帳號已被停用"},
    ),
)

LOGOUT_SUMMARY = "[公開] 使用者登出"
LOGOUT_DESC = """
## 功能說明
從 HttpOnly Cookie 取得 token，將 access／refresh JTI 加入 Redis 黑名單後才清除 Cookie。
refresh Cookie 存在時一定一併撤銷；不接受 body 或 `Authorization` header 傳入 token。

Redis 撤銷失敗時回 503，Cookie 不會被清除，前端應提示使用者重試。
"""
# 可不帶 Cookie（匿名）；帶 Cookie 時須含 refresh_token，單獨 access_token 會回 401
LOGOUT_SECURITY: list[dict[str, list[str]]] = [
    {},
    {"RefreshTokenCookie": []},
    {"AccessTokenCookie": [], "RefreshTokenCookie": []},
]
LOGOUT_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(LogoutRevocationError, description="撤銷失敗，Cookie 不會被清除")
    | doc_from_exc(
        AuthenticationError,
        description="只帶 access_token、缺少 refresh_token 時無法安全登出",
        examples={"Cookie 不完整": "認證 Cookie 不完整，無法安全登出"},
    ),
)

COMPLETE_REGISTRATION_SUMMARY = "[一般] 完成註冊（驗證信箱並設定密碼）"
COMPLETE_REGISTRATION_DESC = """
## 功能說明
使用者點擊驗證信後，前端會顯示設定密碼的表單，
並把系統產生的43字元base64url token與使用者**本人**設定的密碼一起傳到此API；
系統驗證 token 後建立已啟用的帳號（`is_active=true`），密碼雜湊後寫入。

驗證信只證明信箱所有權，所以密碼一律在這一步由持有連結的本人設定，註冊 API 不接收密碼。

密碼規則：至少8碼、需含大小寫字母與數字、UTF-8編碼最多72 bytes。
Production proxy對一般request body設1 MB上限；超過時會在FastAPI解析JSON前回413。
"""
COMPLETE_REGISTRATION_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        AuthenticationError,
        description="驗證失敗（token 不存在、過期或已使用；已使用的 token 消耗後同樣查無資料）",
        examples={"token 無效或已使用": "驗證連結無效或已過期"},
    )
    | doc_from_exc(
        ConflictError,
        description="帳號建立時使用者名稱或 Email 已被使用（含期間改以其他方式完成註冊、或與其他請求競態）",
        examples={
            "Email 已註冊": "此 Email 已完成註冊，請直接登入",
            "使用者名稱衝突": "此使用者名稱已被使用，請重新以其他名稱註冊",
            "名稱或 Email 衝突": "此使用者名稱或 Email 已被使用，請重新以其他資訊註冊",
        },
    )
    | doc_from_exc(
        RoleMissingError,
        description="系統設定錯誤：找不到預設角色",
        examples={"缺少預設角色": "系統錯誤：找不到預設角色"},
    )
    | doc_from_exc(RateLimitError, description="驗證嘗試次數超過限制")
    | {413: {"description": "Request body超過production proxy的1 MB上限"}},
)

RESEND_VERIFICATION_SUMMARY = "[一般] 重送驗證信"
RESEND_VERIFICATION_DESC = """
## 功能說明
使用者可要求重送驗證信。無論該信箱是否存在待驗證的註冊資料，一律回傳相同 200 訊息，
實際寄信由伺服器在背景執行，寄信失敗只記錄於伺服器日誌，不影響回應，
避免前端或攻擊者藉由回應外觀（含寄信故障時的 500）枚舉帳號狀態。
"""
RESEND_VERIFICATION_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        TurnstileVerificationError,
        description="人機驗證失敗",
        examples={"缺少權杖": "缺少人機驗證權杖", "驗證失敗": "人機驗證失敗，請重新驗證"},
    )
    | doc_from_exc(RateLimitError, description="重送驗證信次數超過限制"),
)

GOOGLE_LOGIN_SUMMARY = "[公開] 取得 Google OAuth 授權網址"
GOOGLE_LOGIN_DESC = """
## 前端使用方式
1. 呼叫此 API 取得 `authorization_url` 與 `state`。
2. 將 `state` 存入 `sessionStorage` 後跳轉 Google 授權頁。
3. Google redirect 回前端後，前端驗證 state，呼叫 `/auth/google/callback`。
"""
GOOGLE_LOGIN_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(
        ExternalServiceError,
        description="Google OAuth 尚未設定",
        examples={"缺少 client_id": "Google OAuth 尚未設定"},
    )
    | doc_from_exc(RateLimitError, description="Google 登入請求次數超過限制"),
)

GOOGLE_CALLBACK_SUMMARY = "[公開] Google OAuth Callback"
GOOGLE_CALLBACK_DESC = """
## 功能說明
前端從 redirect query string 取得 `code` 與 `state` 後呼叫此 API。成功後只設定 HttpOnly Cookie，JSON 不含 JWT。
"""
GOOGLE_CALLBACK_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        AuthenticationError,
        description="OAuth 驗證失敗",
        examples={"state 無效": "OAuth state 無效或已過期，請重新登入", "Email 未驗證": "Google 帳號的 Email 尚未驗證"},
    )
    | doc_from_exc(
        GoogleOAuthUnavailableError,
        description="Google 外部 API 請求失敗",
        examples={"Google 服務暫時無法使用": "Google 登入服務暫時無法使用，請稍後再試"},
    )
    | doc_from_exc(RateLimitError, description="Google callback 請求次數超過限制"),
)
