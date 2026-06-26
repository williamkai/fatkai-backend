from typing import Annotated

from fastapi import Depends, Request

from app.api.dependencies.providers.core import RedisDep
from app.core.config import settings
from app.core.setup.rate_limit import check_rate_limit

__all__ = [
    "LoginRateLimitDep",
    "RegisterRateLimitDep",
    "ResendVerificationRateLimitDep",
]


_RATE_LIMIT = settings.RATE_LIMIT


def _make_rate_limiter(times: int, seconds: int):
    """Rate limit 依賴工廠，回傳可直接用於 Depends 的 async 函式。"""

    async def _check(request: Request, redis: RedisDep) -> None:
        await check_rate_limit(request, redis, times=times, seconds=seconds)

    return _check


LoginRateLimitDep = Annotated[
    None,
    Depends(_make_rate_limiter(times=_RATE_LIMIT.login_times, seconds=_RATE_LIMIT.login_seconds)),
]

RegisterRateLimitDep = Annotated[
    None,
    Depends(_make_rate_limiter(times=_RATE_LIMIT.register_times, seconds=_RATE_LIMIT.register_seconds)),
]

ResendVerificationRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.resend_verification_times,
            seconds=_RATE_LIMIT.resend_verification_seconds,
        )
    ),
]
