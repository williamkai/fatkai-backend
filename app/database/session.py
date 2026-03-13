from collections.abc import AsyncGenerator

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.exceptions import DatabaseError  # 💡 使用我們定義的錯誤

# 1. 建立 PostgreSQL 異步引擎
engine = create_async_engine(
    settings.database.postgres.url,
    echo=False,
    # 💡 進階連線池設定
    pool_size=20,  # 保持在池中的連線數
    max_overflow=10,  # 超過 pool_size 後最多可額外建立的連線數
    pool_pre_ping=True,  # 每次取連線前先測一下，防止「連線已失效」錯誤
    pool_recycle=3600,  # 每小時回收連線，避免 DB 端強制中斷
    future=True,
)

# 2. 建立 Session 工廠
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autoflush=False,
    expire_on_commit=False,  # 💡 禁止 commit 後自動過期，避免非同步環境下的 Lazy Load 問題
)


# 3. 依賴注入
async def get_db() -> AsyncGenerator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def save_to_db(session, use_flush=False, instances=None):
    """
    [精簡版] 統一寫入邏輯
    """
    if inst := instances:
        session.add_all(inst) if isinstance(inst, list) else session.add(inst)

    try:
        await session.flush() if use_flush else await session.commit()
    except Exception as e:
        await session.rollback()
        logger.critical(f"❌ DB Error: {e}")
        raise DatabaseError(message=f"資料庫操作失敗: {str(e)}") from e


async def check_db_connection():
    """啟動時測試資料庫連線"""
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception as e:
        # 💡 由它抓錯誤訊息，並轉換成我們定義的 DatabaseError
        # 這樣就不需要回傳 True/False，錯誤會直接「中斷」流程
        raise DatabaseError(message=f"資料庫連線失敗: {str(e)}") from e
