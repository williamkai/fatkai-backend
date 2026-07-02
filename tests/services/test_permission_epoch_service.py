# tests/services/test_permission_epoch_service.py
"""PermissionEpochService 單元測試（Cache-Aside 與 bump 後 Redis 寫入）。"""

from unittest.mock import AsyncMock

import pytest

from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.repositories import UserRepository
from app.shared.constants import PERMISSION_EPOCH_CACHE_TTL_SECONDS, PERMISSION_EPOCH_PREFIX

_USER_ID = 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_for_validation_given_redis_hit_will_not_query_db(
    mock_redis: AsyncMock,
) -> None:
    """get_current_for_validation：Redis hit 時直接回傳，不查 DB。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.get = AsyncMock(return_value=b"3")
    svc = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    epoch = await svc.get_current_for_validation(_USER_ID)

    assert epoch == 3
    user_repo.get_permission_epoch_by_id.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_for_validation_given_redis_miss_will_query_db_and_backfill(
    mock_redis: AsyncMock,
) -> None:
    """get_current_for_validation：Redis miss 時以 user_id PK 查 DB 並 SETEX 回填。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_permission_epoch_by_id = AsyncMock(return_value=5)
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.setex = AsyncMock(return_value=True)
    svc = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    epoch = await svc.get_current_for_validation(_USER_ID)

    assert epoch == 5
    user_repo.get_permission_epoch_by_id.assert_awaited_once_with(_USER_ID)
    mock_redis.setex.assert_awaited_once_with(
        f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}",
        PERMISSION_EPOCH_CACHE_TTL_SECONDS,
        "5",
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_redis_epoch_will_overwrite_without_ttl(mock_redis: AsyncMock) -> None:
    """set_redis_epoch：權限 bump 後以 SET 覆寫 Redis（無 TTL）。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.set = AsyncMock(return_value=True)
    svc = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    await svc.set_redis_epoch(_USER_ID, 7)

    mock_redis.set.assert_awaited_once_with(f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}", "7")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_redis_epoch_given_transient_failure_will_retry(mock_redis: AsyncMock) -> None:
    """set_redis_epoch：短暫失敗時重試，成功則不刪除快取。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.set = AsyncMock(side_effect=[ConnectionError("redis down"), True])
    svc = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    await svc.set_redis_epoch(_USER_ID, 7)

    assert mock_redis.set.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_redis_epoch_given_all_retries_fail_will_delete_cache_key(mock_redis: AsyncMock) -> None:
    """set_redis_epoch：SET 全部失敗時刪除 stale key（M-08）。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.set = AsyncMock(side_effect=ConnectionError("redis down"))
    mock_redis.delete = AsyncMock(return_value=1)
    svc = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    await svc.set_redis_epoch(_USER_ID, 7)

    assert mock_redis.set.await_count == 3
    mock_redis.delete.assert_awaited_once_with(f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_redis_epoch_given_set_fails_then_validation_will_query_db(
    mock_redis: AsyncMock,
) -> None:
    """SET 失敗刪 key 後，get_current_for_validation 應 fallback DB 取得新 epoch。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_permission_epoch_by_id = AsyncMock(return_value=8)
    mock_redis.set = AsyncMock(side_effect=ConnectionError("redis down"))
    mock_redis.delete = AsyncMock(return_value=1)
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.setex = AsyncMock(return_value=True)
    svc = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    await svc.set_redis_epoch(_USER_ID, 8)
    epoch = await svc.get_current_for_validation(_USER_ID)

    assert epoch == 8
    user_repo.get_permission_epoch_by_id.assert_awaited_once_with(_USER_ID)
    mock_redis.setex.assert_awaited_once_with(
        f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}",
        PERMISSION_EPOCH_CACHE_TTL_SECONDS,
        "8",
    )
