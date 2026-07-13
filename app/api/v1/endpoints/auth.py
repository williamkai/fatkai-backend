from fastapi import APIRouter, Request, Response

from app.api.dependencies import (
    AuthServiceDep,
    EmailVerificationServiceDep,
    GoogleOAuthAndroidRateLimitDep,
    GoogleOAuthCallbackRateLimitDep,
    GoogleOAuthLoginRateLimitDep,
    GoogleOAuthServiceDep,
    LoginRateLimitDep,
    ResendVerificationRateLimitDep,
    SocialLoginUseCaseDep,
    TurnstileServiceDep,
    VerifyEmailUseCaseDep,
)
from app.api.v1.docs import auth_doc
from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, ExternalServiceError
from app.core.setup.request_ip import get_client_ip
from app.features.auth.schemas.auth_schema import (
    AndroidGoogleLoginRequest,
    GoogleCallbackRequest,
    GoogleLoginUrlResponse,
    LoginRequest,
    LogoutInput,
    RefreshTokenInput,
    ResendVerificationRequest,
    Token,
    VerifyEmailRequest,
)
from app.shared.base_schema import ResponseSchema

# ─────────────────────────────────────────────────────────────────────────────
# Auth Router
# 全檔 Public；掛載於 /v1/auth
# ─────────────────────────────────────────────────────────────────────────────

router: APIRouter = APIRouter()

# --- 帳密登入 ---

# Turnstile 驗證後發 token；Web 寫 Cookie、Android 讀 JSON


@router.post(
    "/login",
    response_model=ResponseSchema[Token],
    summary=auth_doc.LOGIN_SUMMARY,
    description=auth_doc.LOGIN_DESC,
    responses=auth_doc.LOGIN_RESPONSES,
)
async def login(
    request: Request,
    response: Response,
    data: LoginRequest,
    turnstile: TurnstileServiceDep,
    service: AuthServiceDep,
    _: LoginRateLimitDep,
) -> ResponseSchema[Token]:
    await turnstile.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    token_data = await service.login(data)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return ResponseSchema[Token](data=token_data)


# --- Google OAuth ---


@router.get(
    "/google/login",
    response_model=ResponseSchema[GoogleLoginUrlResponse],
    summary=auth_doc.GOOGLE_LOGIN_SUMMARY,
    description=auth_doc.GOOGLE_LOGIN_DESC,
    responses=auth_doc.GOOGLE_LOGIN_RESPONSES,
)
async def google_login(
    google_service: GoogleOAuthServiceDep,
    _: GoogleOAuthLoginRateLimitDep,
) -> ResponseSchema[GoogleLoginUrlResponse]:
    if not settings.OAUTH.google.client_id:
        raise ExternalServiceError(message="Google OAuth 尚未設定")

    url, state = await google_service.get_authorization_url()

    return ResponseSchema[GoogleLoginUrlResponse](data=GoogleLoginUrlResponse(authorization_url=url, state=state))


@router.post(
    "/google/callback",
    response_model=ResponseSchema[Token],
    summary=auth_doc.GOOGLE_CALLBACK_SUMMARY,
    description=auth_doc.GOOGLE_CALLBACK_DESC,
    responses=auth_doc.GOOGLE_CALLBACK_RESPONSES,
)
async def google_callback(
    response: Response,
    data: GoogleCallbackRequest,
    use_case: SocialLoginUseCaseDep,
    _: GoogleOAuthCallbackRateLimitDep,
) -> ResponseSchema[Token]:
    token_data = await use_case.execute(provider="google", code=data.code, state=data.state)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return ResponseSchema[Token](data=token_data)


@router.post(
    "/google/android",
    response_model=ResponseSchema[Token],
    summary=auth_doc.GOOGLE_ANDROID_SUMMARY,
    description=auth_doc.GOOGLE_ANDROID_DESC,
    responses=auth_doc.GOOGLE_ANDROID_RESPONSES,
)
async def google_android_login(
    data: AndroidGoogleLoginRequest,
    use_case: SocialLoginUseCaseDep,
    _: GoogleOAuthAndroidRateLimitDep,
) -> ResponseSchema[Token]:
    token_data = await use_case.execute_with_id_token(data.id_token)
    return ResponseSchema[Token](data=token_data)


# --- Token ---


@router.post(
    "/refresh",
    response_model=ResponseSchema[Token],
    summary=auth_doc.REFRESH_SUMMARY,
    description=auth_doc.REFRESH_DESC,
    responses=auth_doc.REFRESH_RESPONSES,
)
async def refresh_token(
    request: Request,
    response: Response,
    service: AuthServiceDep,
    data: RefreshTokenInput | None = None,
) -> ResponseSchema[Token]:
    token_str = (data.refresh_token if data and data.refresh_token else None) or request.cookies.get("refresh_token")

    if not token_str:
        raise AuthenticationError(message="缺少 refresh_token")

    token_data = await service.refresh_token(token_str)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return ResponseSchema[Token](data=token_data)


# 黑名單 JTI 並清除 Cookie


@router.post(
    "/logout",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.LOGOUT_SUMMARY,
    description=auth_doc.LOGOUT_DESC,
    responses=auth_doc.LOGOUT_RESPONSES,
)
async def logout(
    request: Request,
    response: Response,
    service: AuthServiceDep,
    data: LogoutInput | None = None,
) -> ResponseSchema[dict[str, str]]:
    access_token = request.cookies.get("access_token") or _get_bearer_token(request)
    refresh_token = request.cookies.get("refresh_token") or (data.refresh_token if data else None)
    await service.logout(access_token=access_token, refresh_token=refresh_token)
    response.delete_cookie("access_token", httponly=True, samesite="lax")
    response.delete_cookie("refresh_token", httponly=True, samesite="lax")
    return ResponseSchema[dict[str, str]](data={"message": "已成功登出並清除 Cookie"})


# --- 信箱驗證 ---


@router.post(
    "/verify-email",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.VERIFY_EMAIL_SUMMARY,
    description=auth_doc.VERIFY_EMAIL_DESC,
    responses=auth_doc.VERIFY_EMAIL_RESPONSES,
)
async def verify_email(data: VerifyEmailRequest, use_case: VerifyEmailUseCaseDep) -> ResponseSchema[dict[str, str]]:
    result = await use_case.execute(data.token)
    return ResponseSchema[dict[str, str]](data=result)


# Turnstile + 重發驗證信


@router.post(
    "/resend-verification",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.RESEND_VERIFICATION_SUMMARY,
    description=auth_doc.RESEND_VERIFICATION_DESC,
    responses=auth_doc.RESEND_VERIFICATION_RESPONSES,
)
async def resend_verification(
    request: Request,
    data: ResendVerificationRequest,
    turnstile: TurnstileServiceDep,
    service: EmailVerificationServiceDep,
    _: ResendVerificationRateLimitDep,
) -> ResponseSchema[dict[str, str]]:
    await turnstile.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    result = await service.resend_verification(data.email)
    return ResponseSchema[dict[str, str]](data=result)


# ─────────────────────────────────────────────────────────────────────────────
# 私有輔助函數
# Cookie 設定與 Bearer token 解析（logout 用）
# ─────────────────────────────────────────────────────────────────────────────


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    """共用邏輯：設定安全 Cookie"""
    is_prod = settings.MODE == "production"
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=is_prod,  # 生產環境強制 HTTPS
        samesite="lax",  # 防禦 CSRF
        max_age=settings.JWT.access_token_expire_minutes * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=is_prod,
        samesite="lax",
        max_age=settings.JWT.refresh_token_expire_days * 24 * 60 * 60,
    )


def _get_bearer_token(request: Request) -> str | None:
    """從 Authorization Header 取出 Bearer token（Android 用）"""
    authorization = request.headers.get("Authorization", "")
    return authorization[7:] if authorization.lower().startswith("bearer ") else None
