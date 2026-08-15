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
        await init_databases()

        async with AsyncSessionLocal() as session:
            await init_system_data(session)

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

        await note_comments_subscriber.stop()
        await chat_subscriber.stop()

    finally:
        logger.info("🛑 System shutting down...")
        await close_databases()
