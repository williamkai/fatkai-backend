# app/api/dependencies/rate_limit.py
from typing import Annotated

from fastapi import Depends, Request

from app.api.dependencies.core import RedisDep
from app.core.config import settings
from app.core.setup.rate_limit import check_rate_limit

__all__ = [
    "LoginRateLimitDep",
    "RegisterRateLimitDep",
    "ResendVerificationRateLimitDep",
]


def _make_rate_limiter(times: int, seconds: int):
    """Rate limit 依賴工廠，回傳可直接用於 Depends 的 async 函式。"""

    async def _check(request: Request, redis: RedisDep) -> None:
        await check_rate_limit(request, redis, times=times, seconds=seconds)

    return _check


rl = settings.RATE_LIMIT

LoginRateLimitDep = Annotated[
    None,
    Depends(_make_rate_limiter(times=rl.login_times, seconds=rl.login_seconds)),
]

RegisterRateLimitDep = Annotated[
    None,
    Depends(_make_rate_limiter(times=rl.register_times, seconds=rl.register_seconds)),
]

ResendVerificationRateLimitDep = Annotated[
    None,
    Depends(_make_rate_limiter(times=rl.resend_verification_times, seconds=rl.resend_verification_seconds)),
]
