from collections.abc import Iterable, Sequence
from typing import NoReturn

from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.exceptions import ModuleUnavailableError, RedisUnavailableError
from app.shared.constants import DISABLED_MODULES_KEY, ModuleCode


class ModuleAvailabilityService:
    """
    全域 Module 停用開關的 Redis 快取（DB `SystemModule.is_active` 為唯一資料來源）。
    停用集合為空代表全部可用；啟動時 rebuild、Admin 更新時同步。
    """

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def ensure_available(self, module_codes: Iterable[ModuleCode]) -> None:
        """任一 Module 被全域停用即拋 ModuleUnavailableError；Redis 失敗時 fail-closed 回 503。"""
        try:
            disabled = await self.redis.smembers(DISABLED_MODULES_KEY)
        except RedisError as exc:
            self._raise_redis_unavailable("module_availability_check", exc)
        if any(code.value in disabled for code in module_codes):
            raise ModuleUnavailableError()

    async def set_disabled(self, module_code: str, *, disabled: bool) -> None:
        try:
            if disabled:
                await self.redis.sadd(DISABLED_MODULES_KEY, module_code)
            else:
                await self.redis.srem(DISABLED_MODULES_KEY, module_code)
        except RedisError as exc:
            self._raise_redis_unavailable("module_availability_sync", exc)

    async def rebuild(self, disabled_codes: Sequence[str]) -> None:
        """以 DB 的停用 Module 取代整個集合（transaction pipeline，避免讀到半套狀態）。"""
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.delete(DISABLED_MODULES_KEY)
            if disabled_codes:
                pipe.sadd(DISABLED_MODULES_KEY, *disabled_codes)
            await pipe.execute()

    @staticmethod
    def _raise_redis_unavailable(operation: str, error: RedisError) -> NoReturn:
        logger.bind(operation=operation, redis_exception=type(error).__name__).warning("Redis 操作失敗")
        raise RedisUnavailableError() from error
