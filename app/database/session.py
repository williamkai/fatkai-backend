from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

# 1. 建立 PostgreSQL 異步引擎
engine = create_async_engine(
    settings.database.postgres.url,  # 讀取巢狀設定
    echo=False,  # (settings.MODE == "development"),
    pool_pre_ping=True,
    future=True,
)

# 2. 建立 Session 工廠
AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, autoflush=False, expire_on_commit=False)


# 3. 依賴注入
async def get_db() -> AsyncGenerator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def check_db_connection():
    """啟動時測試資料庫連線"""
    async with AsyncSessionLocal() as session:
        try:
            await session.execute(text("SELECT 1"))
            return True
        except Exception:
            return False
