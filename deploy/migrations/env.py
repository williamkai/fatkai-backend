import sys
from pathlib import Path

# ⚠️ [新增]: 將專案根目錄加入系統路徑
# 從 env.py 往上推兩層 (parents[2])：migrations -> deploy -> 根目錄
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# ⚠️ [關鍵]: 匯入 ORM Models 的入口包
# 這會觸發 app/models/__init__.py
# 確保所有 Model 都被載入記憶體，Base.metadata 才能抓到它們。
import app.models  # noqa

# ---------------------------------------------------------
# 🔥 1. 專案環境設定匯入
# ---------------------------------------------------------
from app.core.config import settings
from app.database.base import Base

# ---------------------------------------------------------
# Alembic 設定初始化
# ---------------------------------------------------------

# 讀取 alembic.ini 的設定物件
config = context.config

# 1. 設定日誌 (Logging)
# 這是為了讓你在執行 migration 時能在終端機看到輸出的 SQL 或 Info
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 2. 設定監控目標 (Target Metadata)
# 告訴 Alembic 去比對 Base 底下的 Table 和資料庫現況
target_metadata = Base.metadata

# 3. 動態替換資料庫連線 URL
# 強制使用 .env 裡的設定，覆蓋 alembic.ini 的寫死數值 (避免密碼外洩)
# ConfigParser 會做 % 插值，密碼含字面 % 時須雙寫才能讀回原值（L-078）
config.set_main_option("sqlalchemy.url", settings.DATABASE.postgres.url.replace("%", "%%"))


# migration 連線的 lock_timeout（毫秒，asyncpg 以 server_settings 在連線建立時送出）。
# 避免被長交易或備份占住的鎖讓部署無限期等待；刻意不設 statement_timeout，資料型 migration 可能執行很久。
# 僅用於線上模式的 engine，離線模式（--sql）不連線，不受影響。
_MIGRATION_LOCK_TIMEOUT_MS = "30000"


def run_migrations_offline() -> None:
    """
    [離線模式 Offline Mode]
    情境：無法直接連線 DB，或需要產生 SQL 腳本給 DBA 審核時使用。
    指令：alembic upgrade head --sql
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """
    [同步執行器]
    這是真正執行 Migration 的地方，由 run_async_migrations 呼叫。
    """
    context.configure(connection=connection, target_metadata=target_metadata, compare_server_default=True)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """
    [非同步包裝器]
    建立 Async Engine 並連結，然後切換到 Sync 模式執行 Migration。
    """
    # 建立 Async Engine
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args={"server_settings": {"lock_timeout": _MIGRATION_LOCK_TIMEOUT_MS}},
    )

    async with connectable.connect() as connection:
        # 透過 run_sync 執行同步的 do_run_migrations
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """
    [線上模式 Online Mode]
    情境：直接連線 DB 進行升級。
    指令：alembic upgrade head
    """
    asyncio.run(run_async_migrations())


# 判斷執行模式
if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
