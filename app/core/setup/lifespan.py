from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager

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
        # subscriber 清單逐一建立並啟動 RealtimeSubscriber，收到訊息後
        # 呼叫 connection_manager（全 app 共用的同一個 singleton）把訊息 send_text() 給
        # 本 worker 手上對應的 WebSocket 連線。新增訂閱者只需要改 registry.py，這裡不用動。
        async with AsyncExitStack() as cleanup:
            realtime_subscribers = start_realtime_subscribers(redis_manager.get_client(), connection_manager)
            cleanup.push_async_callback(stop_realtime_subscribers, realtime_subscribers)
            logger.info("✅ Realtime pub/sub subscribers started!")

            # 清理先登記再啟動；啟動或停止失敗仍會執行其他清理，且例外照常傳播。
            if settings.IMAGE_TRANSFORM.result_consumer_enabled:
                image_transform_consumer = ImageTransformResultConsumer()
                cleanup.push_async_callback(image_transform_consumer.stop)
                image_transform_consumer.start()
                logger.info("✅ Image transform result consumer started!")

            yield

    finally:
        logger.info("🛑 System shutting down...")
        await close_databases()
