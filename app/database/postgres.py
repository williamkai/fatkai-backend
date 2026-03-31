from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings
from app.core.exceptions import DatabaseError

type DBInstance = DeclarativeBase | list[DeclarativeBase]

engine = create_async_engine(
    settings.DATABASE.postgres.url,
    echo=False,
    pool_size=20,
    max_overflow=10,
    pool_pre_ping=True,
    pool_recycle=3600,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autoflush=False,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession]:
    """
    依賴注入用，以 Request 為交易邊界。
    - 正常結束 → commit
    - 例外 → rollback 並重新拋出
    Repository 只負責 flush，不做 commit/rollback 決策。
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def save_to_db(session: AsyncSession, instances: DBInstance) -> None:
    """
    Repository 專用，只負責 flush，永遠不 commit。
    commit/rollback 由 get_db() 或 transactional() 負責。
    """
    if instances is not None:
        if isinstance(instances, list):
            session.add_all(instances)
        else:
            session.add(instances)

    try:
        await session.flush()
    except Exception as e:
        logger.error(f"❌ DB Flush Error: {e}")
        raise DatabaseError(message=f"資料庫操作失敗: {str(e)}") from e


@asynccontextmanager
async def transactional(session: AsyncSession) -> AsyncGenerator[AsyncSession]:
    """
    明確圈定原子性保護區，用於非 request 流程（bootstrap、背景任務、CLI）。
    已透過 get_db() 注入的 session 請勿使用，避免雙重 commit/rollback。

    用法：
        async with transactional(session) as session:
            await repo_a.create(...)
            await repo_b.update(...)
    """
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise


async def check_db_connection() -> None:
    """啟動時測試資料庫連線"""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as e:
        raise DatabaseError(message=f"資料庫連線失敗: {str(e)}") from e
