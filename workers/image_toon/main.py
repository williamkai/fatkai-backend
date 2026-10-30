import asyncio
import logging
import signal

from redis.asyncio import Redis

from workers.image_toon.config import WorkerSettings
from workers.image_toon.consumer import ensure_consumer_group, run_consumer
from workers.image_toon.inventory import InventoryScanner, publish_inventory_forever
from workers.image_toon.renderer import ToonRenderer

logger = logging.getLogger(__name__)

_SOCKET_TIMEOUT_MARGIN_SECONDS = 10.0


async def main() -> None:
    """worker 入口：連線 Redis、確保 consumer group 存在並定期回報模型清單。

    收到 SIGTERM/SIGINT 後處理完當前 job 再結束。模型參數由每筆 job 訊息帶入，主模型等第一筆 job 才載入。
    """
    settings = WorkerSettings()
    if not settings.models_dir.is_dir():
        logger.warning("models 目錄不存在，模型清單將為空：%s", settings.models_dir)
    renderer = ToonRenderer(settings.models_dir, settings.torch_threads)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    # 固定 RESP2：consumer 依賴 XREADGROUP 的 list 回傳結構。
    # socket timeout 必須大於 XREADGROUP 阻塞時間；redis-py 預設 5 秒，與預設 block_ms 相同會直接逾時
    redis = Redis.from_url(
        settings.redis_connection_url,
        decode_responses=True,
        protocol=2,
        socket_timeout=settings.block_ms / 1000 + _SOCKET_TIMEOUT_MARGIN_SECONDS,
    )
    inventory_task = asyncio.create_task(publish_inventory_forever(redis, InventoryScanner(settings.models_dir), stop))
    try:
        await ensure_consumer_group(redis, settings)
        logger.info("image_toon worker 已啟動：consumer=%s", settings.consumer_name)
        await run_consumer(redis, settings, renderer, stop)
    finally:
        stop.set()
        await inventory_task
        await redis.aclose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(main())
