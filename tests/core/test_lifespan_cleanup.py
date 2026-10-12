"""啟動、關閉失敗時仍清理其他背景工作。"""

from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.setup import lifespan as setup
from app.features.image_transform.result_consumer import ImageTransformResultConsumer

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


@dataclass
class _CleanupMocks:
    consumer: MagicMock
    stop_subscribers: AsyncMock
    close_databases: AsyncMock


@pytest.fixture
def cleanup_mocks(monkeypatch: pytest.MonkeyPatch) -> _CleanupMocks:
    monkeypatch.setattr(setup, "print_banner", MagicMock(spec=setup.print_banner))
    monkeypatch.setattr(setup, "init_databases", AsyncMock(spec=setup.init_databases))
    monkeypatch.setattr(setup, "init_system_data", AsyncMock(spec=setup.init_system_data))
    monkeypatch.setattr(setup, "sync_module_availability", AsyncMock(spec=setup.sync_module_availability))
    session = MagicMock(spec=AsyncSession)
    monkeypatch.setattr(setup, "AsyncSessionLocal", MagicMock(spec=setup.AsyncSessionLocal, return_value=session))
    monkeypatch.setattr(setup.redis_manager, "get_client", MagicMock(spec=setup.redis_manager.get_client))
    monkeypatch.setattr(
        setup, "start_realtime_subscribers", MagicMock(spec=setup.start_realtime_subscribers, return_value=[])
    )
    mocks = _CleanupMocks(
        MagicMock(spec=ImageTransformResultConsumer),
        AsyncMock(spec=setup.stop_realtime_subscribers),
        AsyncMock(spec=setup.close_databases),
    )
    monkeypatch.setattr(setup, "stop_realtime_subscribers", mocks.stop_subscribers)
    monkeypatch.setattr(setup, "close_databases", mocks.close_databases)
    monkeypatch.setattr(
        setup, "ImageTransformResultConsumer", MagicMock(spec=ImageTransformResultConsumer, return_value=mocks.consumer)
    )
    monkeypatch.setattr(setup.settings.IMAGE_TRANSFORM, "result_consumer_enabled", True)
    return mocks


@pytest.mark.parametrize("failure", ("start", "stop", "subscribers", "body"))
async def test_lifespan_given_one_failure_will_stop_all_resources(cleanup_mocks: _CleanupMocks, failure: str) -> None:
    mocks = cleanup_mocks
    if failure in ("start", "stop"):
        getattr(mocks.consumer, failure).side_effect = RuntimeError("probe")
    if failure == "subscribers":
        mocks.stop_subscribers.side_effect = RuntimeError("probe")

    with pytest.raises(RuntimeError, match="probe"):
        async with setup.lifespan(FastAPI()):
            if failure == "body":
                raise RuntimeError("probe")

    mocks.consumer.stop.assert_awaited_once()
    mocks.stop_subscribers.assert_awaited_once()
    mocks.close_databases.assert_awaited_once()
