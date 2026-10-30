# tests/services/test_module_availability_service.py
"""ModuleAvailabilityService 單元測試（Redis 以 AsyncMock 模擬）。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.exceptions import RedisError

from app.core.exceptions import ModuleUnavailableError, RedisUnavailableError
from app.features.user.services.module_availability_service import ModuleAvailabilityService
from app.shared.constants import DISABLED_MODULES_KEY, ModuleCode


def _redis(*, disabled: set[str] | None = None) -> AsyncMock:
    redis = AsyncMock(spec=Redis)
    # redis-py 指令方法非 async def，AsyncMock(spec=) 不會自動產生可 await 的子 mock
    redis.smembers = AsyncMock(return_value=disabled or set())
    redis.sadd = AsyncMock(return_value=1)
    redis.srem = AsyncMock(return_value=1)
    return redis


@pytest.mark.unit
@pytest.mark.asyncio
async def test_ensure_available_given_no_disabled_module_will_pass() -> None:
    """ensure_available：停用集合不含要求的模組時通過。"""
    redis = _redis(disabled={ModuleCode.NOTE.value})

    await ModuleAvailabilityService(redis).ensure_available((ModuleCode.DIET_LOG,))

    redis.smembers.assert_awaited_once_with(DISABLED_MODULES_KEY)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_ensure_available_given_any_disabled_module_will_raise_module_unavailable() -> None:
    """ensure_available：任一要求的模組被停用即拋 ModuleUnavailableError。"""
    redis = _redis(disabled={ModuleCode.BODY_METRIC.value})

    with pytest.raises(ModuleUnavailableError, match="維護中"):
        await ModuleAvailabilityService(redis).ensure_available((ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_ensure_available_given_redis_error_will_fail_closed_with_503() -> None:
    """ensure_available：Redis 失敗時 fail-closed 拋 RedisUnavailableError。"""
    redis = AsyncMock(spec=Redis)
    redis.smembers = AsyncMock(side_effect=RedisError("down"))

    with pytest.raises(RedisUnavailableError):
        await ModuleAvailabilityService(redis).ensure_available((ModuleCode.DIET_LOG,))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_disabled_given_true_and_false_will_add_and_remove_code() -> None:
    """set_disabled：停用時 SADD、啟用時 SREM。"""
    redis = _redis()
    service = ModuleAvailabilityService(redis)

    await service.set_disabled(ModuleCode.NOTE.value, disabled=True)
    await service.set_disabled(ModuleCode.NOTE.value, disabled=False)

    redis.sadd.assert_awaited_once_with(DISABLED_MODULES_KEY, ModuleCode.NOTE.value)
    redis.srem.assert_awaited_once_with(DISABLED_MODULES_KEY, ModuleCode.NOTE.value)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_disabled_given_redis_error_will_raise_sync_error() -> None:
    """set_disabled：Redis 寫入失敗時拋 503，讓 Admin 重試同一 PATCH 以重新同步。"""
    redis = _redis()
    redis.sadd = AsyncMock(side_effect=RedisError("down"))

    with pytest.raises(RedisUnavailableError):
        await ModuleAvailabilityService(redis).set_disabled(ModuleCode.NOTE.value, disabled=True)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rebuild_given_disabled_codes_will_replace_set_atomically() -> None:
    """rebuild：以 transaction pipeline 先清空再寫入 DB 的停用模組。"""
    pipe = MagicMock(spec=Pipeline)
    pipe.execute = AsyncMock(return_value=[])
    redis = _redis()
    redis.pipeline = MagicMock(return_value=pipe)
    pipe.__aenter__ = AsyncMock(return_value=pipe)
    pipe.__aexit__ = AsyncMock(return_value=None)

    await ModuleAvailabilityService(redis).rebuild([ModuleCode.NOTE.value])

    redis.pipeline.assert_called_once_with(transaction=True)
    pipe.delete.assert_called_once_with(DISABLED_MODULES_KEY)
    pipe.sadd.assert_called_once_with(DISABLED_MODULES_KEY, ModuleCode.NOTE.value)
    pipe.execute.assert_awaited_once()
