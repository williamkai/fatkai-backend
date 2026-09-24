import asyncio
import logging
import signal

from redis.asyncio import Redis

from workers.image_toon.config import WorkerSettings
from workers.image_toon.consumer import ensure_consumer_group, run_consumer


async def main() -> None:
    """worker 入口：連線 Redis、確保 consumer group 存在，收到 SIGTERM/SIGINT 後處理完當前 job 再結束。"""
    settings = WorkerSettings()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    # 固定 RESP2：consumer 依賴 XREADGROUP 的 list 回傳結構
    redis = Redis.from_url(settings.redis_url, decode_responses=True, protocol=2)
    try:
        await ensure_consumer_group(redis, settings)
        logging.getLogger(__name__).info("image_toon worker 已啟動：consumer=%s", settings.consumer_name)
        await run_consumer(redis, settings, stop)
    finally:
        await redis.aclose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(main())
