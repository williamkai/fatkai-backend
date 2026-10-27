# tests/services/test_pending_registration_store.py
"""PendingRegistrationStore 單元測試（Redis 失敗路徑以 mock 模擬）。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.asyncio.client import Pipeline
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.exceptions import RedisUnavailableError
from app.features.auth.services.pending_registration_store import PendingRegistrationStore


def _make_failing_pipeline(mock_redis: AsyncMock) -> None:
    """讓 redis.pipeline() 回傳的 async context manager 在 watch() 時直接拋出 RedisError。"""
    pipe = AsyncMock(spec=Pipeline)
    pipe.watch = AsyncMock(side_effect=RedisConnectionError("redis down"))

    # async context manager 替身需自訂 __aenter__/__aexit__，無合適 spec 類別
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=pipe)
    cm.__aexit__ = AsyncMock(return_value=None)
    mock_redis.pipeline = MagicMock(return_value=cm)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_raw_by_token_given_redis_failure_will_raise_redis_unavailable_error(
    mock_redis: AsyncMock,
) -> None:
    mock_redis.get.side_effect = RedisConnectionError("redis down")
    store = PendingRegistrationStore(mock_redis)

    with pytest.raises(RedisUnavailableError) as caught:
        await store.get_raw_by_token("token-x")

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_token_by_email_given_redis_failure_will_raise_redis_unavailable_error(
    mock_redis: AsyncMock,
) -> None:
    mock_redis.get.side_effect = RedisConnectionError("redis down")
    store = PendingRegistrationStore(mock_redis)

    with pytest.raises(RedisUnavailableError) as caught:
        await store.get_token_by_email("user@example.com")

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reserve_registration_given_redis_failure_will_raise_redis_unavailable_error(
    mock_redis: AsyncMock,
) -> None:
    _make_failing_pipeline(mock_redis)
    store = PendingRegistrationStore(mock_redis)

    with pytest.raises(RedisUnavailableError) as caught:
        await store.reserve_registration(
            token="token-x",
            data={"email": "user@example.com", "username": "user"},
        )

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rotate_registration_token_given_redis_failure_will_raise_redis_unavailable_error(
    mock_redis: AsyncMock,
) -> None:
    _make_failing_pipeline(mock_redis)
    store = PendingRegistrationStore(mock_redis)

    with pytest.raises(RedisUnavailableError) as caught:
        await store.rotate_registration_token(old_token="token-x", email="user@example.com")

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_given_redis_failure_will_raise_redis_unavailable_error(
    mock_redis: AsyncMock,
) -> None:
    _make_failing_pipeline(mock_redis)
    store = PendingRegistrationStore(mock_redis)

    with pytest.raises(RedisUnavailableError) as caught:
        await store.delete(token="token-x", email="user@example.com", username="user")

    assert caught.value.status_code == 503
