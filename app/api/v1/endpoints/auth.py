from fastapi import APIRouter, Request, Response
from loguru import logger

from app.api.dependencies import (
    AuthServiceDep,
    CurrentUser,
    EmailVerificationServiceDep,
    GoogleOAuthServiceDep,
    LoginRateLimitDep,
    ResendVerificationRateLimitDep,
    SocialLoginUseCaseDep,
    TurnstileServiceDep,
)
from app.api.v1.docs import auth_doc
from app.core.config import settings
from app.core.exceptions.types import AuthenticationError, ExternalServiceError
from app.core.setup.request_ip import get_client_ip
from app.features.auth.schemas.auth_schema import (
    GoogleCallbackRequest,
    GoogleLoginUrlResponse,
    LoginRequest,
    RefreshTokenInput,
    ResendVerificationRequest,
    Token,
    VerifyEmailRequest,
)
from app.shared.base_schema import ResponseSchema

router: APIRouter = APIRouter()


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


@router.post(
    "/login",
    response_model=ResponseSchema[Token],
    summary=auth_doc.LOGIN_SUMMARY,
    description=auth_doc.LOGIN_DESC,
    responses=auth_doc.LOGIN_RESPONSES,
)
async def login(
    request: Request,
    response: Response,  # 新增 Response 注入
    data: LoginRequest,
    turnstile: TurnstileServiceDep,
    service: AuthServiceDep,
    _: LoginRateLimitDep,
) -> ResponseSchema[Token]:
    # Public Endpoint, no auth required
    await turnstile.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    token_data = await service.login(data)

    # 寫入 Cookie (給 Web)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)

    # 同時回傳 JSON (給 Android)
    return ResponseSchema[Token](data=token_data)


# ─────────────────────────────────────────────────────────────────────────────
# 路由 1：GET /auth/google/login
# 前端點「Google 登入」按鈕時呼叫，取得跳轉 URL
# ─────────────────────────────────────────────────────────────────────────────
@router.get(
    "/google/login",
    response_model=ResponseSchema[GoogleLoginUrlResponse],
    summary=auth_doc.GOOGLE_LOGIN_SUMMARY,
    description=auth_doc.GOOGLE_LOGIN_DESC,
    responses=auth_doc.GOOGLE_LOGIN_RESPONSES,
)
async def google_login(
    google_service: GoogleOAuthServiceDep,
) -> ResponseSchema[GoogleLoginUrlResponse]:
    # Public Endpoint, no auth required
    if not settings.OAUTH.google.client_id:
        raise ExternalServiceError(message="Google OAuth 尚未設定")

    url, state = await google_service.get_authorization_url()

    return ResponseSchema[GoogleLoginUrlResponse](data=GoogleLoginUrlResponse(authorization_url=url, state=state))


# ─────────────────────────────────────────────────────────────────────────────
# 路由 2：POST /auth/google/callback
# 前端從 Google redirect query string 拿到 code + state 後打這支
# ─────────────────────────────────────────────────────────────────────────────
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
) -> ResponseSchema[Token]:
    # Public Endpoint, no auth required
    token_data = await use_case.execute(provider="google", code=data.code, state=data.state)
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return ResponseSchema[Token](data=token_data)


# ─────────────────────────────────────────────────────────────────────────────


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
    # Public Endpoint, no auth required
    # 優先從 Body 抓 (Android)，沒有的話再去 Cookie 抓 (Web)
    token_str = (data.refresh_token if data and data.refresh_token else None) or request.cookies.get("refresh_token")

    if not token_str:
        raise AuthenticationError(message="缺少 refresh_token")

    # 組裝成 Service 層預期的 Schema
    token_data = await service.refresh_token(token_str)

    # 更新 Cookie
    _set_auth_cookies(response, token_data.access_token, token_data.refresh_token)
    return ResponseSchema[Token](data=token_data)


@router.post(
    "/logout",
    response_model=ResponseSchema[dict[str, str]],
    summary="使用者登出",
    description="清除前端的 Access Token 與 Refresh Token Cookie，並將 token 的 JTI 加入黑名單使其立即失效",
)
async def logout(
    request: Request,
    response: Response,
    service: AuthServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[dict[str, str]]:
    refresh_token_str = request.cookies.get("refresh_token")
    refresh_jti: str | None = None
    if refresh_token_str:
        try:
            refresh_payload = service.token_service.decode_refresh_token(refresh_token_str)
            refresh_jti = refresh_payload.get("jti")
        except Exception as exc:
            logger.debug(f"logout：refresh token 解碼失敗，略過 refresh JTI 黑名單: {exc}")

    await service.logout(access_jti=current_user.jti, refresh_jti=refresh_jti)
    response.delete_cookie("access_token", httponly=True, samesite="lax")
    response.delete_cookie("refresh_token", httponly=True, samesite="lax")
    return ResponseSchema[dict[str, str]](data={"message": "已成功登出並清除 Cookie"})


@router.post(
    "/verify-email",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.VERIFY_EMAIL_SUMMARY,
    description=auth_doc.VERIFY_EMAIL_DESC,
    responses=auth_doc.VERIFY_EMAIL_RESPONSES,
)
async def verify_email(
    data: VerifyEmailRequest, service: EmailVerificationServiceDep
) -> ResponseSchema[dict[str, str]]:
    # Public Endpoint, no auth required
    result = await service.verify_email(data.token)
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
    # Public Endpoint, no auth required
    await turnstile.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    result = await service.resend_verification(data.email)
    return ResponseSchema[dict[str, str]](data=result)
