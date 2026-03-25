from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.exceptions import DatabaseError

engine = create_async_engine(
    settings.database.postgres.url,
    echo=False,
    # 💡 進階連線池設定
    pool_size=20,  # 保持在池中的連線數
    max_overflow=10,  # 超過 pool_size 後最多可額外建立的連線數
    pool_pre_ping=True,  # 每次取連線前先測一下，防止「連線已失效」錯誤
    pool_recycle=3600,  # 每小時回收連線，避免 DB 端強制中斷
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autoflush=False,
    expire_on_commit=False,
)


#  依賴注入（Request 生命週期 = 交易生命週期）
async def get_db() -> AsyncGenerator[AsyncSession]:
    """
    每個 Request 共用同一個 Session。
    Request 正常結束 → 統一 commit；發生例外 → 統一 rollback。

    ✅ 本專案的預設策略：以「Request」為交易邊界（transaction boundary）。
    - Repository：只負責 flush（寫入暫存區），不做 commit。
    - Service：預設不做 commit/rollback 決策（避免與 get_db() 的 commit/rollback 重疊）。
      只要 Service 往上拋出例外，本層就會 rollback，確保同一個 request 內的多步驟操作具備原子性。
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

    - 在 API request 內：commit/rollback 由 get_db() 統一處理。
    - 在非 request 流程（例如啟動 bootstrap、背景任務、CLI 腳本）：
      若需要原子性，請使用 transactional() 明確圈定交易邊界。
    """
    if inst := instances:
        session.add_all(inst) if isinstance(inst, list) else session.add(inst)

    try:
        await session.flush()
    except Exception as e:
        logger.error(f"❌ DB Flush Error: {e}")
        raise DatabaseError(message=f"資料庫操作失敗: {str(e)}") from e


@asynccontextmanager
async def transactional(session: AsyncSession) -> AsyncGenerator[AsyncSession]:
    """
    [交易工具] 明確圈定「原子性保護區」，用於跨多個 Repo 的複雜業務操作。

    ✅ 建議使用情境（本專案）：
    - 非 API request 流程：例如啟動 bootstrap、背景任務、CLI 腳本（沒有 get_db() 代管 commit/rollback）。
    - 明確需要「這一段」具備 commit/rollback 的唯一決策者。

    ❌ 不建議使用情境：
    - 已透過 get_db() 注入的 request-scoped session（否則會出現雙重 commit/rollback 決策，交易語意變得難以推理）。

    用法範例：
        async with transactional(self.some_repo.db) as session:
            await self.repo_a.create(data_a)
            await self.repo_b.update(record_id, data_b)
        # 成功 → 自動 commit；任何例外 → 自動 rollback 並重新拋出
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
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception as e:
        # 💡 由它抓錯誤訊息，並轉換成我們定義的 DatabaseError
        # 這樣就不需要回傳 True/False，錯誤會直接「中斷」流程
        raise DatabaseError(message=f"資料庫連線失敗: {str(e)}") from e
