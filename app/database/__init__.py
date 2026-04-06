# app/database/__init__.py
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import AsyncSessionLocal, check_db_connection, engine
from app.database.redis import redis_manager

__all__ = ["AsyncSessionLocal", "init_databases", "close_databases", "AsyncSession"]


async def init_databases() -> None:
    await check_db_connection()
    logger.info("✅ Database connection successful!")

    redis_manager.init()
    await redis_manager.check_connection()
    logger.info("✅ Redis connection successful!")


async def close_databases() -> None:

    await engine.dispose()
    logger.info("👋 Database connection closed.")

    await redis_manager.close()
    logger.info("👋 Redis connection closed.")
