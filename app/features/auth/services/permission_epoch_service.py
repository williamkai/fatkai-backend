from __future__ import annotations

import asyncio

from loguru import logger
from redis.asyncio import Redis

from app.features.user.repositories import UserRepository
from app.shared.constants import PERMISSION_EPOCH_CACHE_TTL_SECONDS, PERMISSION_EPOCH_PREFIX

_REDIS_EPOCH_WRITE_MAX_ATTEMPTS = 3
_REDIS_EPOCH_WRITE_RETRY_DELAY_SECONDS = 0.05


class PermissionEpochService:
    """權限版本號（permission epoch）的 Redis Cache-Aside 與 bump 後快取寫入。"""

    def __init__(self, user_repo: UserRepository, redis: Redis) -> None:
        self.user_repo = user_repo
        self.redis = redis

    async def get_current_for_validation(self, user_id: int) -> int:
        """Cache-Aside：Redis hit 直接回傳；miss 以 user_id PK 查 DB 並 SETEX 回填。"""
        key = self._redis_key(user_id)
        cached = await self.redis.get(key)
        if cached is not None:
            return int(cached)

        epoch = await self.user_repo.get_permission_epoch_by_id(user_id)
        await self.redis.setex(key, PERMISSION_EPOCH_CACHE_TTL_SECONDS, str(epoch))
        return epoch

    async def set_redis_epoch(self, user_id: int, epoch: int) -> None:
        """權限變更 bump 後覆寫 Redis（無 TTL，確保立即生效）。"""
        key = self._redis_key(user_id)
        last_exc: Exception | None = None
        for attempt in range(_REDIS_EPOCH_WRITE_MAX_ATTEMPTS):
            try:
                await self.redis.set(key, str(epoch))
                return
            except Exception as exc:
                last_exc = exc
                if attempt < _REDIS_EPOCH_WRITE_MAX_ATTEMPTS - 1:
                    await asyncio.sleep(_REDIS_EPOCH_WRITE_RETRY_DELAY_SECONDS)

        logger.warning(f"permission_epoch Redis 寫入失敗 user_id={user_id}: {last_exc}")
        await self._invalidate_redis_epoch_cache(user_id)

    async def _invalidate_redis_epoch_cache(self, user_id: int) -> None:
        """SET 失敗時刪除 stale key，迫使下次驗證 fallback DB（M-08）。"""
        try:
            await self.redis.delete(self._redis_key(user_id))
        except Exception as exc:
            logger.warning(f"permission_epoch Redis 刪除快取失敗 user_id={user_id}: {exc}")

    @staticmethod
    def _redis_key(user_id: int) -> str:
        return f"{PERMISSION_EPOCH_PREFIX}{user_id}"
