from fastapi import APIRouter, Request, Response

from app.api.dependencies import (
    AccessTokenCookieDocDep,
    AuthServiceDep,
    EmailVerificationServiceDep,
    GoogleOAuthCallbackRateLimitDep,
    GoogleOAuthLoginRateLimitDep,
    GoogleOAuthServiceDep,
    LoginRateLimitDep,
    RefreshCookieDep,
    ResendVerificationRateLimitDep,
    SocialLoginUseCaseDep,
    TurnstileServiceDep,
    VerifyEmailRateLimitDep,
    VerifyEmailUseCaseDep,
)
from app.api.v1.docs import auth_doc
from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, ExternalServiceError
from app.core.setup.request_ip import get_client_ip
from app.features.auth.schemas.auth_schema import (
    AuthSessionRead,
    GoogleCallbackRequest,
    GoogleLoginUrlResponse,
    LoginRequest,
    ResendVerificationRequest,
    VerifyEmailRequest,
)
from app.features.auth.types import AuthTokens
from app.shared.base_schema import ResponseSchema

# ─────────────────────────────────────────────────────────────────────────────
# Auth Router
# 全檔 Public；掛載於 /v1/auth
# ─────────────────────────────────────────────────────────────────────────────

router: APIRouter = APIRouter()


@router.post(
    "/login",
    response_model=ResponseSchema[AuthSessionRead],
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
) -> ResponseSchema[AuthSessionRead]:
    await turnstile.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    token_data = await service.login(data)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return _session_response(token_data)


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
    response_model=ResponseSchema[AuthSessionRead],
    summary=auth_doc.GOOGLE_CALLBACK_SUMMARY,
    description=auth_doc.GOOGLE_CALLBACK_DESC,
    responses=auth_doc.GOOGLE_CALLBACK_RESPONSES,
)
async def google_callback(
    response: Response,
    data: GoogleCallbackRequest,
    use_case: SocialLoginUseCaseDep,
    _: GoogleOAuthCallbackRateLimitDep,
) -> ResponseSchema[AuthSessionRead]:
    token_data = await use_case.execute(provider="google", code=data.code, state=data.state)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return _session_response(token_data)


@router.post(
    "/refresh",
    response_model=ResponseSchema[AuthSessionRead],
    summary=auth_doc.REFRESH_SUMMARY,
    description=auth_doc.REFRESH_DESC,
    responses=auth_doc.REFRESH_RESPONSES,
)
async def refresh_token(
    request: Request,
    response: Response,
    service: AuthServiceDep,
    _refresh_cookie_doc: RefreshCookieDep,  # 僅供 OpenAPI 宣告 Cookie scheme；實際讀取走下一行 request.cookies
) -> ResponseSchema[AuthSessionRead]:
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        raise AuthenticationError(message="缺少 refresh_token Cookie")
    token_data = await service.refresh_token(refresh_token)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return _session_response(token_data)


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
    _access_cookie_doc: AccessTokenCookieDocDep,  # 僅供 OpenAPI 宣告 Cookie scheme；實際讀取走下面 request.cookies
    _refresh_cookie_doc: RefreshCookieDep,  # 同上，宣告 refresh_token Cookie scheme
) -> ResponseSchema[dict[str, str]]:
    access_token = request.cookies.get("access_token")
    refresh_token = request.cookies.get("refresh_token")
    if refresh_token:
        await service.logout(refresh_token=refresh_token, access_token=access_token)
    elif access_token:
        raise AuthenticationError(message="認證 Cookie 不完整，無法安全登出")
    _clear_auth_cookies(response)
    return ResponseSchema[dict[str, str]](data={"message": "已成功登出"})


@router.post(
    "/verify-email",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.VERIFY_EMAIL_SUMMARY,
    description=auth_doc.VERIFY_EMAIL_DESC,
    responses=auth_doc.VERIFY_EMAIL_RESPONSES,
)
async def verify_email(
    data: VerifyEmailRequest,
    use_case: VerifyEmailUseCaseDep,
    _: VerifyEmailRateLimitDep,
) -> ResponseSchema[dict[str, str]]:
    result = await use_case.execute(data.token)
    return ResponseSchema[dict[str, str]](data=result)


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
# Cookie 與安全的 Session response
# ─────────────────────────────────────────────────────────────────────────────


def _session_response(token_data: AuthTokens) -> ResponseSchema[AuthSessionRead]:
    return ResponseSchema[AuthSessionRead](data=AuthSessionRead(user=token_data.user))


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    """設定 HttpOnly Cookie。"""
    is_prod = settings.MODE == "production"
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=is_prod,
        samesite="lax",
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


def _clear_auth_cookies(response: Response) -> None:
    """以相同 Cookie 屬性清除完整 Web Session。"""
    is_prod = settings.MODE == "production"
    response.delete_cookie("access_token", httponly=True, secure=is_prod, samesite="lax")
    response.delete_cookie("refresh_token", httponly=True, secure=is_prod, samesite="lax")
