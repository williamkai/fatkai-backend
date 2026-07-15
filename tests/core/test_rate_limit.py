"""Rate limit 核心與 OAuth 端點整合測試。"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import Request

from app.core.exceptions.types import RateLimitError
from app.core.setup.rate_limit import check_rate_limit


class _FakePipeline:
    def __init__(self, count: int) -> None:
        self._count = count

    def zremrangebyscore(self, *_args: object, **_kwargs: object) -> _FakePipeline:
        return self

    def zadd(self, *_args: object, **_kwargs: object) -> _FakePipeline:
        return self

    def zcard(self, *_args: object, **_kwargs: object) -> _FakePipeline:
        return self

    def expire(self, *_args: object, **_kwargs: object) -> _FakePipeline:
        return self

    async def execute(self) -> list[object]:
        return [0, True, self._count, True]


def _http_request(path: str) -> Request:
    scope = {
        "type": "http",
        "path": path,
        "headers": [],
        "client": ("127.0.0.1", 50000),
        "method": "POST",
        "server": ("testserver", 80),
        "scheme": "http",
    }
    return Request(scope)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_check_rate_limit_given_exceeded_will_raise() -> None:
    """滑動窗口超過門檻時拋 RateLimitError。"""
    redis = MagicMock()
    redis.pipeline = MagicMock(return_value=_FakePipeline(11))

    with pytest.raises(RateLimitError):
        await check_rate_limit(
            _http_request("/v1/auth/google/android"),
            redis,
            times=10,
            seconds=60,
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_check_rate_limit_given_redis_error_will_fail_closed() -> None:
    """Redis 異常時 fail-closed 拋 RateLimitError。"""
    redis = MagicMock()
    redis.pipeline = MagicMock(side_effect=RuntimeError("redis down"))

    with pytest.raises(RateLimitError):
        await check_rate_limit(
            _http_request("/v1/auth/google/login"),
            redis,
            times=10,
            seconds=60,
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_google_oauth_android_limiter_given_exceeded_will_raise() -> None:
    """M-R3-07：Android OAuth limiter 超過門檻時拋 RateLimitError。"""
    from app.api.dependencies.guards.rate_limit import _make_rate_limiter

    limiter = _make_rate_limiter(times=10, seconds=60)
    redis = MagicMock()
    with patch(
        "app.api.dependencies.guards.rate_limit.check_rate_limit",
        AsyncMock(side_effect=RateLimitError()),
    ) as mock_check:
        with pytest.raises(RateLimitError):
            await limiter(_http_request("/v1/auth/google/android"), redis)
        mock_check.assert_awaited_once()
        call = mock_check.await_args
        assert call is not None
        assert call.kwargs == {"times": 10, "seconds": 60}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_google_oauth_login_limiter_given_exceeded_will_raise() -> None:
    """M-R3-07：Web OAuth login limiter 超過門檻時拋 RateLimitError。"""
    from app.api.dependencies.guards.rate_limit import _make_rate_limiter

    limiter = _make_rate_limiter(times=10, seconds=60)
    redis = MagicMock()
    with patch(
        "app.api.dependencies.guards.rate_limit.check_rate_limit",
        AsyncMock(side_effect=RateLimitError()),
    ) as mock_check:
        with pytest.raises(RateLimitError):
            await limiter(_http_request("/v1/auth/google/login"), redis)
        mock_check.assert_awaited_once()
        call = mock_check.await_args
        assert call is not None
        assert call.kwargs["times"] == 10


@pytest.mark.unit
@pytest.mark.asyncio
async def test_diet_log_batch_limiter_given_exceeded_will_raise() -> None:
    """M-R3-12：diet batch limiter 超過門檻時拋 RateLimitError。"""
    from app.api.dependencies.guards.rate_limit import _make_rate_limiter
    from app.core.config import settings

    limiter = _make_rate_limiter(
        times=settings.RATE_LIMIT.diet_log_batch_times,
        seconds=settings.RATE_LIMIT.diet_log_batch_seconds,
    )
    redis = MagicMock()
    with patch(
        "app.api.dependencies.guards.rate_limit.check_rate_limit",
        AsyncMock(side_effect=RateLimitError()),
    ) as mock_check:
        with pytest.raises(RateLimitError):
            await limiter(_http_request("/v1/diet-logs/batch"), redis)
        mock_check.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_workout_write_limiter_given_exceeded_will_raise() -> None:
    """M-R3-12：workout write limiter 超過門檻時拋 RateLimitError。"""
    from app.api.dependencies.guards.rate_limit import _make_rate_limiter
    from app.core.config import settings

    limiter = _make_rate_limiter(
        times=settings.RATE_LIMIT.workout_write_times,
        seconds=settings.RATE_LIMIT.workout_write_seconds,
    )
    redis = MagicMock()
    with patch(
        "app.api.dependencies.guards.rate_limit.check_rate_limit",
        AsyncMock(side_effect=RateLimitError()),
    ) as mock_check:
        with pytest.raises(RateLimitError):
            await limiter(_http_request("/v1/workout-logs/"), redis)
        mock_check.assert_awaited_once()
