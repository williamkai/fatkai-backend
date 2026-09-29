# tests/services/test_image_transform_result_consumer.py
"""ImageTransformResultConsumer 單元測試：殘留輸出檔的定期清除（M-013）。"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.features.image_transform import result_consumer
from app.features.image_transform.result_consumer import ImageTransformResultConsumer


def _patch_service(monkeypatch: pytest.MonkeyPatch, service: AsyncMock) -> None:
    session_cm = MagicMock()
    session_cm.__aenter__ = AsyncMock(return_value=MagicMock())
    session_cm.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(result_consumer, "AsyncSessionLocal", MagicMock(return_value=session_cm))
    monkeypatch.setattr(result_consumer, "_build_service", MagicMock(return_value=service))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_unregistered_if_due_given_interval_not_elapsed_will_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    service = AsyncMock()
    _patch_service(monkeypatch, service)
    consumer = ImageTransformResultConsumer()

    await consumer._purge_unregistered_if_due()  # 第一次：到期，執行
    await consumer._purge_unregistered_if_due()  # 間隔未到：略過

    service.purge_unregistered_outputs.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_unregistered_if_due_given_failure_will_swallow_and_not_break_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = AsyncMock()
    service.purge_unregistered_outputs = AsyncMock(side_effect=OSError("uploads unreadable"))
    _patch_service(monkeypatch, service)
    consumer = ImageTransformResultConsumer()

    await consumer._purge_unregistered_if_due()  # 不應拋出

    service.purge_unregistered_outputs.assert_awaited_once()
