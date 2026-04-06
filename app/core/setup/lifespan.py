from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from loguru import logger

from app.core.bootstrap import init_system_data
from app.core.utils.banner import print_banner
from app.database import AsyncSessionLocal, close_databases, init_databases


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    print_banner()
    logger.info("🚀 System starting up...")

    try:
        await init_databases()

        async with AsyncSessionLocal() as session:
            await init_system_data(session)

        yield

    finally:
        logger.info("🛑 System shutting down...")
        await close_databases()
