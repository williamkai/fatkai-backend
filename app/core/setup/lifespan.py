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

    await check_db_connection()
    logger.info("✅ Database connection successful!")

    async with AsyncSessionLocal() as session:
        await init_system_data(session)

    try:
        yield
    finally:
        await engine.dispose()
        logger.info("👋 Database connection closed.")
