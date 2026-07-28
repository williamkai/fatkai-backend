import asyncio
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions.types import EpochSyncError
from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.repositories import UserRepository
from app.shared.constants import PERMISSION_EPOCH_CACHE_TTL_SECONDS, PERMISSION_EPOCH_PREFIX

_USER_ID = 1


class EpochRedisDouble:
    def __init__(self, *, pause_backfill: bool = False, pause_epoch: int | None = None) -> None:
        self.values: dict[str, str] = {}
        self.pause_backfill = pause_backfill
        self.pause_epoch = pause_epoch
        self.started = asyncio.Event()
        self.resume = asyncio.Event()

    async def get(self, key: str) -> bytes | None:
        value = self.values.get(key)
        return value.encode() if value is not None else None

    async def set(self, *, name: str, value: str, ex: int, nx: bool) -> bool:
        if self.pause_backfill:
            self.started.set()
            await self.resume.wait()
        if nx and name in self.values:
            return False
        self.values[name] = value
        return True

    async def execute_command(self, _command: str, _script: str, _keys: int, key: str, epoch: str, _ttl: str) -> int:
        if self.pause_epoch == int(epoch):
            self.started.set()
            await self.resume.wait()
        current = int(self.values[key]) if key in self.values else None
        if current is None or int(epoch) > current:
            self.values[key] = epoch
            return 1
        return 0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_for_validation_given_redis_hit_will_not_query_db(mock_redis: AsyncMock) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.get = AsyncMock(return_value=b"3")
    service = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    assert await service.get_current_for_validation(_USER_ID) == 3
    user_repo.get_permission_epoch_by_id.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_for_validation_given_redis_miss_will_backfill_with_set_nx(mock_redis: AsyncMock) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_permission_epoch_by_id = AsyncMock(return_value=5)
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.set = AsyncMock(return_value=True)
    service = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    assert await service.get_current_for_validation(_USER_ID) == 5
    mock_redis.set.assert_awaited_once_with(
        name=f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}",
        value="5",
        ex=PERMISSION_EPOCH_CACHE_TTL_SECONDS,
        nx=True,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_prepublish_epoch_given_newer_epoch_will_use_atomic_max_with_ttl(mock_redis: AsyncMock) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.execute_command = AsyncMock(return_value=1)
    service = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    await service.prepublish_epoch(_USER_ID, 7)

    args = mock_redis.execute_command.await_args.args
    assert args[:3] == ("EVAL", args[1], 1)
    assert args[2:] == (1, f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}", "7", "60")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_repair_epoch_given_committed_epoch_will_use_atomic_max_without_ttl(mock_redis: AsyncMock) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.execute_command = AsyncMock(return_value=1)
    service = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    await service.repair_epoch(_USER_ID, 8)

    args = mock_redis.execute_command.await_args.args
    assert args[2:] == (1, f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}", "8", "0")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_prepublish_epoch_given_transient_failure_will_retry(mock_redis: AsyncMock) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.execute_command = AsyncMock(side_effect=[ConnectionError("redis down"), 1])
    service = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    await service.prepublish_epoch(_USER_ID, 7)

    assert mock_redis.execute_command.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_prepublish_epoch_given_all_retries_fail_will_raise_epoch_sync_error(mock_redis: AsyncMock) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.execute_command = AsyncMock(side_effect=ConnectionError("redis down"))
    service = PermissionEpochService(user_repo=user_repo, redis=mock_redis)

    with pytest.raises(EpochSyncError):
        await service.prepublish_epoch(_USER_ID, 7)

    assert mock_redis.execute_command.await_count == 3


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_for_validation_given_bump_before_backfill_will_return_newer_epoch() -> None:
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_permission_epoch_by_id = AsyncMock(return_value=7)
    redis = EpochRedisDouble(pause_backfill=True)
    service = PermissionEpochService(user_repo=user_repo, redis=redis)  # type: ignore[arg-type]

    validation = asyncio.create_task(service.get_current_for_validation(_USER_ID))
    await redis.started.wait()
    await service.prepublish_epoch(_USER_ID, 8)
    redis.resume.set()

    assert await validation == 8
    assert redis.values[f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}"] == "8"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_prepublish_epoch_given_reverse_completion_will_preserve_highest_epoch() -> None:
    user_repo = AsyncMock(spec=UserRepository)
    redis = EpochRedisDouble(pause_epoch=8)
    service = PermissionEpochService(user_repo=user_repo, redis=redis)  # type: ignore[arg-type]

    older = asyncio.create_task(service.prepublish_epoch(_USER_ID, 8))
    await redis.started.wait()
    await service.prepublish_epoch(_USER_ID, 9)
    redis.resume.set()
    await older

    assert redis.values[f"{PERMISSION_EPOCH_PREFIX}{_USER_ID}"] == "9"
