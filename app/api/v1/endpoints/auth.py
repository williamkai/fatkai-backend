from typing import Literal, TypedDict

from fastapi import APIRouter, BackgroundTasks, Request, Response

from app.api.dependencies import (
    AuthRefreshRateLimitDep,
    AuthServiceDep,
    CompleteRegistrationRateLimitDep,
    CompleteRegistrationUseCaseDep,
    EmailVerificationServiceDep,
    GoogleOAuthCallbackRateLimitDep,
    GoogleOAuthLoginRateLimitDep,
    GoogleOAuthServiceDep,
    LoginRateLimitDep,
    RefreshCookieDep,
    ResendVerificationRateLimitDep,
    SocialLoginUseCaseDep,
    TurnstileServiceDep,
)
from app.api.v1.docs import auth_doc
from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, ExternalServiceError
from app.core.request_ip import get_client_ip
from app.features.auth.schemas.auth_schema import (
    AuthSessionRead,
    CompleteRegistrationRequest,
    GoogleCallbackRequest,
    GoogleLoginUrlResponse,
    LoginRequest,
    ResendVerificationRequest,
)
from app.features.auth.services.email_verification_service import RESEND_VERIFICATION_MESSAGE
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
    _rate_limit: AuthRefreshRateLimitDep,
    _: RefreshCookieDep,  # 僅供 OpenAPI 宣告 Cookie scheme；實際讀取走下一行 request.cookies
) -> ResponseSchema[AuthSessionRead]:
    token_value = request.cookies.get("refresh_token")
    if not token_value:
        raise AuthenticationError(message="缺少 refresh_token Cookie")
    token_data = await service.refresh_token(token_value)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return _session_response(token_data)


@router.post(
    "/logout",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.LOGOUT_SUMMARY,
    description=auth_doc.LOGOUT_DESC,
    responses=auth_doc.LOGOUT_RESPONSES,
    openapi_extra={"security": auth_doc.LOGOUT_SECURITY},
)
async def logout(
    request: Request,
    response: Response,
    service: AuthServiceDep,
) -> ResponseSchema[dict[str, str]]:
    access_token = request.cookies.get("access_token")
    refresh_token = request.cookies.get("refresh_token")
    # 僅有 access_token（refresh 已遺失或過期）時仍撤銷 access JTI 並清 Cookie，避免使用者卡在登出不了的狀態
    if refresh_token or access_token:
        await service.logout(refresh_token=refresh_token, access_token=access_token)
    _clear_auth_cookies(response)
    return ResponseSchema[dict[str, str]](data={"message": "已成功登出"})


@router.post(
    "/complete-registration",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.COMPLETE_REGISTRATION_SUMMARY,
    description=auth_doc.COMPLETE_REGISTRATION_DESC,
    responses=auth_doc.COMPLETE_REGISTRATION_RESPONSES,
)
async def complete_registration(
    data: CompleteRegistrationRequest,
    use_case: CompleteRegistrationUseCaseDep,
    _: CompleteRegistrationRateLimitDep,
) -> ResponseSchema[dict[str, str]]:
    result = await use_case.execute(data.token, data.password)
    return ResponseSchema[dict[str, str]](data=result)


@router.post(
    "/resend-verification",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.RESEND_VERIFICATION_SUMMARY,
    description=auth_doc.RESEND_VERIFICATION_DESC,
    responses=auth_doc.RESEND_VERIFICATION_RESPONSES,
)
async def resend_verification(  # noqa: PLR0913
    request: Request,
    data: ResendVerificationRequest,
    background_tasks: BackgroundTasks,
    turnstile: TurnstileServiceDep,
    service: EmailVerificationServiceDep,
    _: ResendVerificationRateLimitDep,
) -> ResponseSchema[dict[str, str]]:
    await turnstile.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    # 寄信放背景：有無待驗證註冊都回相同 200，寄信故障也不會讓回應洩漏帳號狀態（L-083）
    verify_link = await service.prepare_resend_verification(data.email)
    if verify_link is not None:
        background_tasks.add_task(service.send_verification_link, data.email, verify_link)
    return ResponseSchema[dict[str, str]](data={"message": RESEND_VERIFICATION_MESSAGE})


# ─────────────────────────────────────────────────────────────────────────────
# 私有輔助函數
# Cookie 與安全的 Session response
# ─────────────────────────────────────────────────────────────────────────────


def _session_response(token_data: AuthTokens) -> ResponseSchema[AuthSessionRead]:
    return ResponseSchema[AuthSessionRead](data=AuthSessionRead(user=token_data.user))


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    """設定 HttpOnly Cookie。"""
    options = _auth_cookie_options()
    response.set_cookie(
        key="access_token",
        value=access_token,
        **options,
        max_age=settings.JWT.access_token_expire_minutes * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        **options,
        max_age=settings.JWT.refresh_token_expire_days * 24 * 60 * 60,
    )


def _clear_auth_cookies(response: Response) -> None:
    """以相同 Cookie 屬性清除完整 Web Session。"""
    options = _auth_cookie_options()
    response.delete_cookie("access_token", **options)
    response.delete_cookie("refresh_token", **options)


class _AuthCookieOptions(TypedDict):
    httponly: bool
    secure: bool
    samesite: Literal["lax"]


def _auth_cookie_options() -> _AuthCookieOptions:
    """設定與清除 Cookie 共用相同屬性，並在呼叫時讀取環境設定。"""
    return {"httponly": True, "secure": settings.MODE == "production", "samesite": "lax"}
