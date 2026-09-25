"""PermissionEpochService 真實 Redis 整合測試：commit 後 repair 必須讓 epoch 永不過期（C-B03-01）。"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis

from app.database.redis import redis_manager
from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.repositories import UserRepository
from app.shared.constants import PERMISSION_EPOCH_PREFIX

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_USER_ID = 424242
_NO_EXPIRY = -1


async def _cached_epoch(redis: Redis, key: str) -> int:
    raw = await redis.get(key)
    assert raw is not None
    return int(raw)


async def test_repair_epoch_given_prepublished_same_epoch_will_remove_ttl() -> None:
    """prepublish 寫入 N（60 秒 TTL）後 repair 同一個 N，key 必須變成永不過期；
    否則過期後可能被延遲的舊 DB 讀值以 SET NX 回填，讓已撤銷的 token 在快取 TTL 內重新通過。"""
    key = f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}"
    async with redis_manager.get_client() as redis:
        service = PermissionEpochService(AsyncMock(spec=UserRepository), redis)

        await service.prepublish_epoch(_USER_ID, 6)
        assert await redis.pttl(key) > 0

        await service.repair_epoch(_USER_ID, 6)

        assert await redis.pttl(key) == _NO_EXPIRY
        assert await _cached_epoch(redis, key) == 6


async def test_repair_epoch_given_newer_epoch_already_cached_will_not_downgrade() -> None:
    """單調性不變：repair 較舊的 epoch 不得覆寫較新的值。"""
    key = f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}"
    async with redis_manager.get_client() as redis:
        service = PermissionEpochService(AsyncMock(spec=UserRepository), redis)

        await service.repair_epoch(_USER_ID, 7)
        await service.repair_epoch(_USER_ID, 6)

        assert await _cached_epoch(redis, key) == 7
        assert await redis.pttl(key) == _NO_EXPIRY
