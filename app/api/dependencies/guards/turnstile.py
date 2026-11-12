"""從驗證過的請求資料執行 CAPTCHA，並先完成對應的限流檢查。"""

from typing import Annotated

from fastapi import Depends, Request

from app.api.dependencies.providers.integrations import TurnstileClientDep
from app.core.request_ip import get_client_ip
from app.features.auth.schemas.auth_schema import LoginRequest, ResendVerificationRequest
from app.features.user.schemas.user_schema import UserCreate

from .rate_limit import LoginRateLimitDep, RegisterRateLimitDep, ResendVerificationRateLimitDep


async def require_login_turnstile(
    request: Request, data: LoginRequest, client: TurnstileClientDep, _: LoginRateLimitDep
) -> LoginRequest:
    await client.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    return data


async def require_register_turnstile(
    request: Request, user_in: UserCreate, client: TurnstileClientDep, _: RegisterRateLimitDep
) -> UserCreate:
    await client.verify(token=user_in.turnstile_token, remote_ip=get_client_ip(request))
    return user_in


async def require_resend_verification_turnstile(
    request: Request, data: ResendVerificationRequest, client: TurnstileClientDep, _: ResendVerificationRateLimitDep
) -> ResendVerificationRequest:
    await client.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    return data


LoginTurnstileDep = Annotated[LoginRequest, Depends(require_login_turnstile)]
RegisterTurnstileDep = Annotated[UserCreate, Depends(require_register_turnstile)]
ResendVerificationTurnstileDep = Annotated[ResendVerificationRequest, Depends(require_resend_verification_turnstile)]
