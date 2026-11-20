from app.core.exceptions.base import AppExceptionError


# ==========================================
# 1. 認證與權限相關 (401, 403)
# ==========================================
class AuthenticationError(AppExceptionError):
    status_code, code, message = 401, "AUTH_FAILED", "認證失敗"


class TokenExpiredError(AuthenticationError):
    code, message = "AUTH_TOKEN_EXPIRED", "憑證已過期"


class AccessDeniedError(AppExceptionError):
    status_code, code, message = 403, "AUTH_ACCESS_DENIED", "權限不足"


class ChatRoomBannedError(AccessDeniedError):
    """使用者已被房主／管理員移出聊天室（member.banned_at 不為 None）。"""

    code, message = "CHAT_ROOM_BANNED", "您已被移出此聊天室"


class ChatRoomPasswordError(AccessDeniedError):
    """非公開聊天室密碼未帶或錯誤。"""

    code, message = "CHAT_ROOM_PASSWORD_INCORRECT", "密碼錯誤"


class ChatRoomPasswordLockedError(AccessDeniedError):
    """同一使用者對同一非公開聊天室密碼錯誤次數過多，暫時鎖定（鎖定期間不驗證密碼）。"""

    code, message = "CHAT_ROOM_PASSWORD_LOCKED", "密碼錯誤次數過多，請稍後再試"


# ==========================================
# 2. 資源操作相關 (404, 409)
# ==========================================
class NotFoundError(AppExceptionError):
    status_code, code, message = 404, "RES_NOT_FOUND", "資源不存在"


class ConflictError(AppExceptionError):
    status_code, code, message = 409, "RES_CONFLICT", "資源衝突"


class UserConflictError(ConflictError):
    code, message = "USER_CONFLICT", "使用者已存在"


class FinanceAccountArchivedError(ConflictError):
    code, message = "FINANCE_ACCOUNT_ARCHIVED", "交易涉及的帳戶不存在或已封存，請先重新啟用所有帳戶"


class ShippingAddressLimitError(ConflictError):
    code, message = "SHOP_ADDRESS_LIMIT", "收件資料最多可保存 20 筆"


class CheckoutVariantsError(ConflictError):
    code, message = "SHOP_VARIANTS_UNPURCHASABLE", "部分商品規格已無法購買"


class CheckoutTotalMismatchError(ConflictError):
    code, message = "SHOP_TOTAL_MISMATCH", "金額已變更，請確認最新金額後重新結帳"


class OrderStateConflictError(ConflictError):
    code, message = "SHOP_ORDER_STATE_CONFLICT", "訂單目前狀態不允許此操作"


class PaymentWindowClosedError(ConflictError):
    code, message = "SHOP_PAYMENT_WINDOW_CLOSED", "訂單已進入付款期限前 30 分鐘，請重新下單"


class PaymentAttemptsExhaustedError(ConflictError):
    code, message = "SHOP_PAYMENT_ATTEMPTS_EXHAUSTED", "訂單付款嘗試次數已達上限，請重新下單"


class StoreMapSessionNotFoundError(NotFoundError):
    code, message = "SHOP_STORE_MAP_NOT_FOUND", "找不到可領取的門市選擇"


# ==========================================
# 3. 業務邏輯與資料驗證 (400)
# ==========================================
class BusinessError(AppExceptionError):
    status_code, code, message = 400, "BIZ_RULE_VIOLATION", "違反業務規則"


class NotificationNotConfiguredError(BusinessError):
    """VAPID 金鑰未設定（settings.VAPID.public_key / private_key 任一為空）時嘗試送推播。"""

    code, message = "NOTIFICATION_NOT_CONFIGURED", "推播服務尚未設定 VAPID 金鑰"


class PasswordTooLongError(BusinessError):
    code, message = "PASSWORD_TOO_LONG", "密碼的UTF-8編碼不可超過72 bytes"


class TurnstileVerificationError(BusinessError):
    """Cloudflare Turnstile siteverify 未通過。"""

    code, message = "TURNSTILE_FAILED", "人機驗證失敗，請重新驗證"


class ShippingFieldsError(BusinessError):
    code, message = "SHOP_SHIPPING_FIELDS_INVALID", "貨運種類與填寫的欄位不一致"


class StoreMapUnsupportedError(BusinessError):
    code, message = "SHOP_STORE_MAP_UNSUPPORTED", "此超商品牌不支援門市地圖"


class PaymentNotificationInvalidError(BusinessError):
    code, message = "SHOP_PAYMENT_NOTIFICATION_INVALID", "付款通知驗證失敗"


class CheckoutShippingMismatchError(BusinessError):
    code, message = "SHOP_SHIPPING_MISMATCH", "收件資料與貨運方式的種類或超商品牌不符"


class OrderAmountLimitError(BusinessError):
    code, message = "SHOP_ORDER_AMOUNT_LIMIT", "訂單金額超過上限"


class ValidationDocError(AppExceptionError):
    """僅用於 Swagger 文件展示"""

    status_code, code, message = 422, "VALIDATION_ERROR", "參數驗證失敗"


class UnsupportedRequestError(AppExceptionError):
    """請求格式合法，但目前版本尚未支援該能力（不得默默忽略）。"""

    status_code, code, message = 422, "REQUEST_NOT_SUPPORTED", "目前尚不支援此請求內容"


# ==========================================
# 4. 限流 (429)
# ==========================================
class RateLimitError(AppExceptionError):
    status_code, code, message = 429, "RATE_LIMIT_EXCEEDED", "請求過於頻繁，請稍後再試"


# ==========================================
# 5. 系統與伺服器內部錯誤 (500)
# ==========================================
class DatabaseError(AppExceptionError):
    status_code, code, message = 500, "DB_ERROR", "資料庫操作失敗"


class RoleMissingError(AppExceptionError):
    status_code, code, message = 500, "SYS_ROLE_MISSING", "系統角色設定缺失"


class ExternalServiceError(AppExceptionError):
    status_code, code, message = 500, "SYS_EXTERNAL_SERVICE_ERROR", "外部服務異常"


class EmailSendError(ExternalServiceError):
    code, message = "SYS_EMAIL_SEND_FAILED", "驗證信寄送失敗，請稍後再試"


class ServiceUnavailableError(AppExceptionError):
    status_code, code, message = 503, "SYS_UNAVAILABLE", "服務暫時無法使用，請稍後再試"


class GoogleOAuthUnavailableError(ServiceUnavailableError):
    code, message = "AUTH_GOOGLE_UNAVAILABLE", "Google 登入服務暫時無法使用，請稍後再試"


class TurnstileUnavailableError(ServiceUnavailableError):
    code, message = "AUTH_TURNSTILE_UNAVAILABLE", "人機驗證服務暫時無法使用，請稍後再試"


class RedisUnavailableError(ServiceUnavailableError):
    code, message = "SYS_REDIS_UNAVAILABLE", "服務狀態暫時無法確認，請稍後再試"


class ModuleUnavailableError(ServiceUnavailableError):
    code, message = "MODULE_UNAVAILABLE", "此模組維護中，請稍後再試"


class FileStorageError(ServiceUnavailableError):
    code, message = "SYS_FILE_STORAGE_UNAVAILABLE", "檔案儲存服務暫時無法使用，請稍後再試"


class LogoutRevocationError(ServiceUnavailableError):
    code, message = "AUTH_LOGOUT_REVOCATION_FAILED", "無法完成登出，請稍後再試"


class EpochSyncError(ServiceUnavailableError):
    code, message = "AUTH_EPOCH_SYNC_FAILED", "權限狀態快取同步失敗，請稍後再試"


class OrderNumberUnavailableError(ServiceUnavailableError):
    code, message = "SHOP_ORDER_NUMBER_UNAVAILABLE", "無法產生訂單編號，請重試"
