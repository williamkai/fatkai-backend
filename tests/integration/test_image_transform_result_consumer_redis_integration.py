"""ImageTransformResultConsumer 對真實 Redis Stream 的 pending 恢復整合測試（S7）。"""

from __future__ import annotations

import pytest

from app.features.image_transform import result_consumer
from app.features.image_transform.constants import PAYLOAD_FIELD, RESULT_CONSUMER_GROUP, RESULT_STREAM
from app.features.image_transform.result_consumer import ImageTransformResultConsumer

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_pending_entries_given_restart_or_dead_consumer_will_be_recovered_and_acked(
    clean_transactional_redis: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """舊 consumer 取出但未確認的訊息：同名重啟以 id 0 讀回；不同名（舊 PID 已停止）閒置後被認領。"""
    handled: list[str] = []

    async def handle(self: ImageTransformResultConsumer, fields: dict[str, str]) -> None:
        handled.append(fields[PAYLOAD_FIELD])

    monkeypatch.setattr(ImageTransformResultConsumer, "_handle_entry", handle)
    monkeypatch.setattr(result_consumer, "_PENDING_MIN_IDLE_MS", 0)

    dead = ImageTransformResultConsumer()
    dead._consumer_name = "dead-1"
    survivor = ImageTransformResultConsumer()
    survivor._consumer_name = "survivor-2"
    try:
        await dead._ensure_group()
        redis = dead._redis
        for payload in ("m1", "m2", "m3"):
            await redis.xadd(RESULT_STREAM, {PAYLOAD_FIELD: payload})
        # dead 取出 3 筆但從不確認（模擬批次處理中被停止）
        await redis.xreadgroup(RESULT_CONSUMER_GROUP, "dead-1", {RESULT_STREAM: ">"}, count=10)
        assert await dead._own_pending_count() == 3

        # 同名重啟：以 id 0 讀回並處理
        await dead._drain_own_pending()
        assert handled == ["m1", "m2", "m3"]
        assert await dead._own_pending_count() == 0

        # 另一批只留給「已死」consumer，由存活 consumer 認領
        await redis.xadd(RESULT_STREAM, {PAYLOAD_FIELD: "m4"})
        await redis.xreadgroup(RESULT_CONSUMER_GROUP, "dead-1", {RESULT_STREAM: ">"}, count=10)
        await survivor._reclaim_stale_pending_if_due()

        assert handled == ["m1", "m2", "m3", "m4"]
        assert await dead._own_pending_count() == 0
    finally:
        await dead._redis.aclose()
        await survivor._redis.aclose()
