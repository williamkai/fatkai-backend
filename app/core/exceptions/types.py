from app.core.exceptions.base import AppExceptionError


# ==========================================
# 1. 認證與權限相關 (Authentication & Authorization)
# ==========================================
class AuthenticationError(AppExceptionError):
    status_code = 401
    code = "AUTH_FAILED"
    message = "認證失敗"


class TokenExpiredError(AuthenticationError):
    """繼承 AuthenticationError，自動沿用 401 狀態碼"""

    code = "AUTH_TOKEN_EXPIRED"
    message = "憑證已過期"


class AccessDeniedError(AppExceptionError):
    status_code = 403
    code = "AUTH_ACCESS_DENIED"
    message = "權限不足"


class AccountLockedError(AppExceptionError):
    """歸類移至認證區塊，屬於登入時的拒絕存取狀態"""

    status_code = 400
    code = "AUTH_LOCKED"
    message = "帳號被鎖定"


# ==========================================
# 2. 資源操作相關 (Resource Management)
# ==========================================
class NotFoundError(AppExceptionError):
    status_code = 404
    code = "RES_NOT_FOUND"
    message = "資源不存在"


class ConflictError(AppExceptionError):
    status_code = 409
    code = "RES_CONFLICT"
    message = "資源衝突"


# ==========================================
# 3. 業務邏輯與資料驗證 (Business Rules & Validation)
# ==========================================
class UserConflictError(ConflictError):
    """改為繼承 ConflictError，自動沿用 409 狀態碼"""

    code = "USER_CONFLICT"
    message = "此 Email 或使用者名稱已被註冊"


class BusinessError(AppExceptionError):
    status_code = 422
    code = "BIZ_RULE_VIOLATION"
    message = "違反業務規則"


class ValidationDocError(AppExceptionError):
    """僅供 Swagger 文件展示用 (實際 422 攔截在 handler.py)"""

    status_code = 422
    code = "VALIDATION_ERROR"
    message = "參數驗證失敗"


# ==========================================
# 4. 系統與伺服器內部錯誤 (System & Internal)
# ==========================================
class DatabaseError(AppExceptionError):
    status_code = 500
    code = "DB_ERROR"
    message = "資料庫操作失敗"


class RoleMissingError(AppExceptionError):
    status_code = 500
    code = "SYS_ROLE_MISSING"
    message = "系統錯誤：找不到預設角色設定"
