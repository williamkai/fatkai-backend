from __future__ import annotations

import asyncio

from loguru import logger
from redis.asyncio import Redis

from app.core.exceptions.types import EpochSyncError
from app.features.user.repositories import UserRepository
from app.shared.constants import PERMISSION_EPOCH_CACHE_TTL_SECONDS, PERMISSION_EPOCH_PREFIX

_REDIS_EPOCH_WRITE_MAX_ATTEMPTS = 3
_REDIS_EPOCH_WRITE_RETRY_DELAY_SECONDS = 0.05
_PRECOMMIT_EPOCH_TTL_SECONDS = 60

# Lua 腳本：確保 Redis 中的 epoch 單調遞增，避免被舊的非同步任務覆寫。
# 預發布值保有短 TTL；若 DB commit 前程序中斷，只會暫時拒絕舊 token，絕不會放行它。
_LUA_MAX_SET = """
local current = tonumber(redis.call('get', KEYS[1]))
local incoming = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
if current == nil or incoming > current then
    if ttl > 0 then
        redis.call('set', KEYS[1], ARGV[1], 'EX', ttl)
    else
        redis.call('set', KEYS[1], ARGV[1])
    end
    return 1
end
-- commit 後 repair 寫入與預發布相同的 epoch：值不變，只移除預發布的 TTL（C-B03-01）
if incoming == current and ttl == 0 then
    redis.call('persist', KEYS[1])
    return 1
end
return 0
"""


class PermissionEpochService:
    """權限版本號（permission epoch）的 Redis Cache-Aside 與 bump 後快取寫入。"""

    def __init__(self, user_repo: UserRepository, redis: Redis) -> None:
        self.user_repo = user_repo
        self.redis = redis

    async def get_current_for_validation(self, user_id: int) -> int:
        """Cache-Aside：Redis hit 直接回傳；miss 以 user_id PK 查 DB 並 SET NX 回填。"""
        key = self._redis_key(user_id)
        cached = await self.redis.get(key)
        if cached is not None:
            return int(cached)

        epoch = await self.user_repo.get_permission_epoch_by_id(user_id)

        # 修正 H-B01-01：使用 SET NX 避免覆寫到其他請求剛剛 bump 的新 epoch
        success = await self.redis.set(
            name=key,
            value=str(epoch),
            ex=PERMISSION_EPOCH_CACHE_TTL_SECONDS,
            nx=True,
        )

        if not success:
            # 若 NX 失敗，代表有其他請求剛寫入，重讀一次並取兩者較大值
            newer_cached = await self.redis.get(key)
            if newer_cached is not None:
                return max(epoch, int(newer_cached))

        return epoch

    async def prepublish_epoch(self, user_id: int, epoch: int) -> None:
        """在 DB commit 前發布短效、單調遞增的 epoch，確保權限變更 fail-closed。"""
        await self._publish_epoch(user_id, epoch, _PRECOMMIT_EPOCH_TTL_SECONDS)

    async def repair_epoch(self, user_id: int, epoch: int) -> None:
        """在 DB commit 後以無 TTL epoch 修復 cache，避免預發布過期回填舊值。"""
        await self._publish_epoch(user_id, epoch, 0)

    async def _publish_epoch(self, user_id: int, epoch: int, ttl_seconds: int) -> None:
        key = self._redis_key(user_id)
        last_exc: Exception | None = None

        for attempt in range(_REDIS_EPOCH_WRITE_MAX_ATTEMPTS):
            try:
                await self.redis.execute_command("EVAL", _LUA_MAX_SET, 1, key, str(epoch), str(ttl_seconds))
                return
            except Exception as exc:
                last_exc = exc
                if attempt < _REDIS_EPOCH_WRITE_MAX_ATTEMPTS - 1:
                    await asyncio.sleep(_REDIS_EPOCH_WRITE_RETRY_DELAY_SECONDS)

        logger.bind(
            operation="permission_epoch_publish",
            user_id=user_id,
            redis_exception=type(last_exc).__name__,
        ).warning("permission_epoch Redis 寫入失敗")
        raise EpochSyncError() from last_exc

    @staticmethod
    def _redis_key(user_id: int) -> str:
        return f"{PERMISSION_EPOCH_PREFIX}{user_id}"
