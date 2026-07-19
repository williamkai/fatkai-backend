"""Rate limit 核心與 OAuth 端點整合測試。"""

from typing import get_args
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import Request
from fastapi.params import Depends as DependsParam
from loguru import logger
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.exceptions.types import RateLimitError
from app.core.setup.rate_limit import check_rate_limit


class _FakePipeline:
    def __init__(self, count: int) -> None:
        self._count = count
        self.key: str | None = None

    def zremrangebyscore(self, *_args: object, **_kwargs: object) -> _FakePipeline:
        return self

    def zadd(self, key: str, *_args: object, **_kwargs: object) -> _FakePipeline:
        self.key = key
        return self

    def zcard(self, *_args: object, **_kwargs: object) -> _FakePipeline:
        return self

    def expire(self, *_args: object, **_kwargs: object) -> _FakePipeline:
        return self

    async def execute(self) -> list[object]:
        return [0, True, self._count, True]


def _http_request(path: str, client_ip: str = "127.0.0.1") -> Request:
    scope = {
        "type": "http",
        "path": path,
        "headers": [],
        "client": (client_ip, 50000),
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
            _http_request("/v1/auth/google/login"),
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
async def test_check_rate_limit_given_redis_timeout_will_fail_closed_with_429() -> None:
    redis = MagicMock()
    redis.pipeline = MagicMock(side_effect=RedisTimeoutError("stalled"))

    with pytest.raises(RateLimitError) as caught:
        await check_rate_limit(
            _http_request("/v1/workout-logs/1"),
            redis,
            times=30,
            seconds=60,
        )

    assert caught.value.status_code == 429
    assert isinstance(caught.value.__cause__, RedisTimeoutError)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_check_rate_limit_given_exceeded_will_not_log_raw_client_ip() -> None:
    canary_ip = "198.51.100.77"
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(str(message)), format="{message} {extra}")
    redis = MagicMock()
    redis.pipeline = MagicMock(return_value=_FakePipeline(11))

    try:
        with pytest.raises(RateLimitError):
            await check_rate_limit(_http_request("/v1/auth/google/login", canary_ip), redis, times=10, seconds=60)
    finally:
        logger.remove(sink_id)

    assert canary_ip not in "".join(messages)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_check_rate_limit_given_redis_error_will_not_log_raw_client_ip() -> None:
    canary_ip = "203.0.113.88"
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(str(message)), format="{message} {extra}")
    redis = MagicMock()
    redis.pipeline = MagicMock(side_effect=RuntimeError("redis down"))

    try:
        with pytest.raises(RateLimitError):
            await check_rate_limit(_http_request("/v1/auth/google/login", canary_ip), redis, times=10, seconds=60)
    finally:
        logger.remove(sink_id)

    assert canary_ip not in "".join(messages)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_check_rate_limit_given_logical_bucket_will_ignore_dynamic_path() -> None:
    """同一高成本surface的不同resource ID必須共用bucket。"""
    pipeline = _FakePipeline(1)
    redis = MagicMock()
    redis.pipeline = MagicMock(return_value=pipeline)

    await check_rate_limit(
        _http_request("/v1/notes/public/123"),
        redis,
        times=20,
        seconds=60,
        bucket="public_note_read",
    )

    assert pipeline.key == "rate_limit:public_note_read:127.0.0.1"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_email_rate_dependency_given_request_will_use_shared_bucket() -> None:
    from app.api.dependencies.guards.rate_limit import VerifyEmailRateLimitDep

    dependency = next(item for item in get_args(VerifyEmailRateLimitDep) if isinstance(item, DependsParam))
    limiter = dependency.dependency
    assert limiter is not None
    pipeline = _FakePipeline(1)
    redis = MagicMock()
    redis.pipeline = MagicMock(return_value=pipeline)

    await limiter(_http_request("/v1/auth/verify-email"), redis)

    assert pipeline.key == "rate_limit:verify_email:127.0.0.1"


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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_workout_write_rate_dependency_given_dynamic_ids_will_share_post_bucket() -> None:
    from app.api.dependencies.guards.rate_limit import WorkoutWriteRateLimitDep

    dependency = next(item for item in get_args(WorkoutWriteRateLimitDep) if isinstance(item, DependsParam))
    limiter = dependency.dependency
    assert limiter is not None
    keys: list[str | None] = []

    for path in ("/v1/workout-logs/", "/v1/workout-logs/1", "/v1/workout-logs/999"):
        pipeline = _FakePipeline(1)
        redis = MagicMock()
        redis.pipeline = MagicMock(return_value=pipeline)
        await limiter(_http_request(path), redis)
        keys.append(pipeline.key)

    assert keys == ["rate_limit:workout_write:127.0.0.1"] * 3
