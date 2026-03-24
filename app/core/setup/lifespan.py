from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from loguru import logger

from app.core.bootstrap import init_system_data
from app.core.utils.banner import print_banner
from app.database.session import AsyncSessionLocal, check_db_connection, engine


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    print_banner()
    logger.info("🚀 System starting up...")

    try:
        await check_db_connection()
        logger.info("✅ Database connection successful!")

        async with AsyncSessionLocal() as session:
            await init_system_data(session)

        yield

    finally:
        logger.info("🛑 System shutting down...")
        await engine.dispose()
        logger.info("👋 Database connection closed.")
