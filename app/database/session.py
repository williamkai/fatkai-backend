from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.exceptions import DatabaseError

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


# 3. 依賴注入（Request 生命週期 = 交易生命週期）
async def get_db() -> AsyncGenerator[AsyncSession]:
    """
    每個 Request 共用同一個 Session。
    Request 正常結束 → 統一 commit；發生例外 → 統一 rollback。
    Repository 只需 flush（暫存），commit 決策權在此處與 Service 層。
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def save_to_db(session: AsyncSession, instances: Any = None) -> None:
    """
    [Repository 專用工具] 只負責 flush（寫入暫存區），永遠不 commit。
    commit 的決策權屬於 Service 層（transactional）或 Request 生命週期（get_db）。
    """
    if inst := instances:
        session.add_all(inst) if isinstance(inst, list) else session.add(inst)

    try:
        await session.flush()
    except Exception as e:
        await session.rollback()
        logger.critical(f"❌ DB Flush Error: {e}")
        raise DatabaseError(message=f"資料庫操作失敗: {str(e)}") from e


@asynccontextmanager
async def transactional(session: AsyncSession) -> AsyncGenerator[AsyncSession]:
    """
    [Service 層工具] 明確圈定「原子性保護區」，用於跨多個 Repo 的複雜業務操作。

    使用情境：當一個 Service 方法內有多個步驟必須「同時成功或同時失敗」時使用。
    若只是單一 Repo 的簡單操作，直接依賴 get_db() 的 auto-commit 即可，不需要此工具。

    用法範例：
        async with transactional(self.some_repo.db) as session:
            await self.repo_a.create(data_a)
            await self.repo_b.update(id, data_b)
        # 成功 → 自動 commit；任何例外 → 自動 rollback 並重新拋出
    """
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise


async def check_db_connection():
    """啟動時測試資料庫連線"""
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception as e:
        # 💡 由它抓錯誤訊息，並轉換成我們定義的 DatabaseError
        # 這樣就不需要回傳 True/False，錯誤會直接「中斷」流程
        raise DatabaseError(message=f"資料庫連線失敗: {str(e)}") from e
