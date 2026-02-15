from app.core.exceptions.base import AppExceptionError


# --- 1. 認證相關 ---
class AuthenticationError(AppExceptionError):
    status_code = 401
    code = "AUTH_FAILED"
    message = "認證失敗"


class TokenExpiredError(AuthenticationError):
    code = "AUTH_TOKEN_EXPIRED"
    message = "憑證已過期"


class AccessDeniedError(AppExceptionError):
    status_code = 403
    code = "AUTH_ACCESS_DENIED"
    message = "權限不足"


# --- 2. 資源相關 ---
class NotFoundError(AppExceptionError):
    status_code = 404
    code = "RES_NOT_FOUND"
    message = "資源不存在"


class ConflictError(AppExceptionError):
    status_code = 409
    code = "RES_CONFLICT"
    message = "資源衝突"


# --- 3. 業務邏輯 ---
class BusinessError(AppExceptionError):
    status_code = 422
    code = "BIZ_RULE_VIOLATION"
    message = "違反業務規則"


# --- 4. 系統與資料庫 ---
class DatabaseError(AppExceptionError):
    status_code = 500
    code = "DB_ERROR"
    message = "資料庫操作失敗"
