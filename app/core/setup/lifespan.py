from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from loguru import logger

from app.core.bootstrap import init_system_data
from app.core.realtime import RealtimeSubscriber, connection_manager
from app.core.utils.banner import print_banner
from app.database import AsyncSessionLocal, close_databases, init_databases
from app.database.redis import redis_manager
from app.features.chat.constants import CHAT_ROOM_CHANNEL_PATTERN
from app.features.note.constants import NOTE_COMMENTS_CHANNEL_PATTERN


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

        # 這裡是整條「WS 推播」架構在 app 啟動時真正被接上的地方：
        # 每個 RealtimeSubscriber 各自對一個 Redis pattern 做 psubscribe，收到訊息後
        # 呼叫 connection_manager（全 app 共用的同一個 singleton）把訊息 send_text() 給
        # 本 worker 手上對應的 WebSocket 連線。note 留言跟 chat 訊息用兩個獨立的
        # pattern／實例，彼此不會互相收到對方的訊息。
        note_comments_subscriber = RealtimeSubscriber(
            redis=redis_manager.get_client(),
            connection_manager=connection_manager,
            pattern=NOTE_COMMENTS_CHANNEL_PATTERN,
        )
        note_comments_subscriber.start()

        chat_subscriber = RealtimeSubscriber(
            redis=redis_manager.get_client(),
            connection_manager=connection_manager,
            pattern=CHAT_ROOM_CHANNEL_PATTERN,
        )
        chat_subscriber.start()
        logger.info("✅ Realtime pub/sub subscribers started!")

        yield

        # app 關閉時對稱地停止兩個背景監聽任務，避免 process 退出時留下還在跑的 asyncio.Task。
        await note_comments_subscriber.stop()
        await chat_subscriber.stop()

    finally:
        logger.info("🛑 System shutting down...")
        await close_databases()
