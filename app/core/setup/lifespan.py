from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from loguru import logger

from app.core.bootstrap import init_system_data, sync_module_availability
from app.core.config import settings
from app.core.realtime import connection_manager, start_realtime_subscribers, stop_realtime_subscribers
from app.core.utils.banner import print_banner
from app.database import AsyncSessionLocal, close_databases, init_databases
from app.database.redis import redis_manager
from app.features.image_transform.result_consumer import ImageTransformResultConsumer


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    print_banner()
    logger.info("🚀 System starting up...")

    try:
        # init_databases() 內部會呼叫 redis_manager.init() 建立連線池（見 database/redis.py），
        # 之後 redis_manager.get_client() 才能拿到可用的 Redis client；WS 推播用的 Redis
        # 跟一般業務程式碼（rate limit、token 黑名單等）共用同一個連線池，不是獨立的 Redis。
        await init_databases()

        async with AsyncSessionLocal() as session:
            await init_system_data(session)
            # Redis 重啟或被清空後，依 DB 重建模組全域停用集合，避免停用中的模組被放行
            await sync_module_availability(session, redis_manager.get_client())

        # 這裡是整條「WS 推播」架構在 app 啟動時真正被接上的地方：依 registry.py 的
        # REALTIME_CHANNEL_PATTERNS 清單逐一建立並啟動 RealtimeSubscriber，收到訊息後
        # 呼叫 connection_manager（全 app 共用的同一個 singleton）把訊息 send_text() 給
        # 本 worker 手上對應的 WebSocket 連線。新增訂閱者只需要改 registry.py，這裡不用動。
        realtime_subscribers = start_realtime_subscribers(redis_manager.get_client(), connection_manager)
        logger.info("✅ Realtime pub/sub subscribers started!")

        # 圖片轉換：接收背景 worker 回報的結果並回寫 Job；測試模式關閉（見 ImageTransformConfig）
        image_transform_consumer: ImageTransformResultConsumer | None = None
        if settings.IMAGE_TRANSFORM.result_consumer_enabled:
            image_transform_consumer = ImageTransformResultConsumer()
            image_transform_consumer.start()
            logger.info("✅ Image transform result consumer started!")

        yield

        # app 關閉時對稱地停止所有背景監聽任務，避免 process 退出時留下還在跑的 asyncio.Task。
        await stop_realtime_subscribers(realtime_subscribers)
        if image_transform_consumer is not None:
            await image_transform_consumer.stop()

    finally:
        logger.info("🛑 System shutting down...")
        await close_databases()
