from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from loguru import logger
from sqlalchemy import Result, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.sql import Executable

from app.core.config import settings
from app.core.exceptions import DatabaseError
from app.core.setup.sql_debug import bind_sql_count_to_session

type DBInstance = DeclarativeBase | list[DeclarativeBase]

# 連線層級逾時（毫秒，asyncpg 以 server_settings 在連線建立時送出）。
# 配合連線預算（known-design §70，僅 80 條上限）：避免卡住的鎖或慢查詢長期占住連線而耗盡 pool。
# 僅作用於本 app engine；Alembic（deploy/migrations/env.py）自建 engine，只另設 lock_timeout（30 秒）。
_LOCK_TIMEOUT_MS = "10000"
_STATEMENT_TIMEOUT_MS = "60000"

engine = create_async_engine(
    settings.DATABASE.postgres.url,
    echo=False,
    # 連線預算（known-design §70）：4 workers × (10 + 10) = 80 ≤ PG 可用 97（max_connections 100 − 保留 3）
    pool_size=10,
    max_overflow=10,
    pool_pre_ping=True,
    pool_recycle=3600,
    hide_parameters=True,
    connect_args={"server_settings": {"lock_timeout": _LOCK_TIMEOUT_MS, "statement_timeout": _STATEMENT_TIMEOUT_MS}},
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autoflush=False,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession]:
    """
    FastAPI 依賴注入用，作為 Request 生命週期的最後防線。

    - 寫入型操作 (POST/PATCH/DELETE)：應由 Service 層在邏輯結束時主動執行 await session.commit()，
      以確保資料在 Response 回傳前已落地，避免前端 Race Condition。
    - 讀取型操作 (GET)：可由本依賴項在 yield 結束後自動處理。
    - 安全機制：若 Service 忘記 commit 或發生未預期錯誤，此處會進行最終的 commit 或 rollback。
    """
    async with AsyncSessionLocal() as session:
        bind_sql_count_to_session(session)
        try:
            yield session
            if session.in_transaction():
                await session.commit()
        except Exception:
            await session.rollback()
            raise


async def save_to_db(session: AsyncSession, instances: DBInstance) -> None:
    """
    Repository 專用封裝，負責將變更同步至資料庫緩衝區 (Flush)。

    - 僅執行 flush()：確保資料庫分配 ID、檢查約束，但不結束事務。
    - 事務邊界管理：提交決策權交由 Service (業務邊界) 或 transactional (區塊邊界)。
    """
    if instances is not None:
        if isinstance(instances, list):
            session.add_all(instances)
        else:
            session.add(instances)

    try:
        await session.flush()
    except Exception as e:
        _log_db_failure("flush", e)
        raise DatabaseError() from e  # 不把 DB 細節（constraint name、column value）暴露給 caller


async def execute_write(session: AsyncSession, stmt: Executable) -> Result[Any]:
    """Repository 專用封裝：執行 Core UPDATE／DELETE，並與 save_to_db 一致地包成 DatabaseError。

    Core 語句由 execute() 立即送出，唯一鍵／外鍵衝突會在此拋出原生 IntegrityError；
    Service 依 `DatabaseError.__cause__` 判斷衝突（known-design §10），因此必須在這裡統一包裝。
    """
    try:
        return await session.execute(stmt)
    except Exception as e:
        _log_db_failure("execute", e)
        raise DatabaseError() from e


@asynccontextmanager
async def transactional(session: AsyncSession) -> AsyncGenerator[AsyncSession]:
    """
    明確圈定原子性保護區，用於非 request 流程（如背景任務、CLI）。

    與 get_db 不同，此處強制在退出區塊時 commit，適合與請求週期無關的獨立工作單元。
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
        _log_db_failure("connection_check", e)
        raise DatabaseError(message="資料庫連線失敗") from e


def _log_db_failure(operation: str, error: Exception) -> None:
    """只記錄不含statement parameters的穩定DB診斷欄位。"""
    context = {
        "operation": operation,
        "db_exception": type(error).__name__,
    }
    constraint = safe_constraint_name(error)
    if constraint is not None:
        context["db_constraint"] = constraint
    logger.bind(**context).error("資料庫操作失敗")


def safe_constraint_name(error: Exception) -> str | None:
    """從 SQLAlchemy 例外（IntegrityError 等）安全取出違反的 constraint／unique index 名稱；
    只接受一般 SQL identifier，拒絕把 driver 自由文字帶入呼叫端（log 或錯誤分流判斷）。
    跨層共用：本模組的連線失敗記錄與業務層依 constraint 名稱分流不同 IntegrityError 原因
    （例如 body_metric_service 區分 client_uuid 唯一鍵 vs 同日重複）都靠這個函式。"""
    original = getattr(error, "orig", None)
    constraint: object = None
    # asyncpg 經 SQLAlchemy 轉接時，orig 是轉譯後的 DBAPI 例外，constraint_name 在其 __cause__
    # （原始的 asyncpg UniqueViolationError）上；psycopg 則放在 orig.diag。三處依序嘗試。
    for candidate in (original, getattr(original, "__cause__", None)):
        constraint = getattr(candidate, "constraint_name", None)
        if constraint is None:
            constraint = getattr(getattr(candidate, "diag", None), "constraint_name", None)
        if constraint is not None:
            break
    if not isinstance(constraint, str) or not constraint.isascii():
        return None
    if not constraint or len(constraint) > 128:
        return None
    return constraint if all(char.isalnum() or char == "_" for char in constraint) else None
