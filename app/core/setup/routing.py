import asyncio
from collections.abc import Awaitable, Callable

from fastapi import FastAPI
from loguru import logger

from app.core.exceptions.types import DatabaseError, ServiceUnavailableError
from app.database.postgres import check_db_connection
from app.database.redis import redis_manager

_READY_CHECK_TIMEOUT_SECONDS = 3


def init_system_routes(app: FastAPI) -> None:
    """
    初始化系統級路由（如健康檢查、版本資訊等）
    """

    @app.get("/health", tags=["System"], include_in_schema=False)
    async def health_check() -> dict[str, str]:
        """
        Docker 健康檢查端點，不顯示在 Swagger 文件中
        """
        return {"status": "ok"}

    # 供外部監控使用；刻意不接 Docker healthcheck（DB 掛掉時重啟 backend 無益，只會造成重啟風暴）
    @app.get("/ready", tags=["System"], include_in_schema=False)
    async def readiness_check() -> dict[str, str]:
        """就緒檢查：PostgreSQL 與 Redis 皆可連線才回 ok，否則 503（不回傳內部細節）。"""
        await _ensure_dependency_ready("postgres", check_db_connection)
        await _ensure_dependency_ready("redis", redis_manager.check_connection)
        return {"status": "ok"}


# ─────────────────────────────────────────────────────────────────────────────
async def _ensure_dependency_ready(name: str, check: Callable[[], Awaitable[None]]) -> None:
    """執行單一依賴檢查；逾時或失敗一律轉成 503，細節只進 log。"""
    try:
        async with asyncio.timeout(_READY_CHECK_TIMEOUT_SECONDS):
            await check()
    except (DatabaseError, TimeoutError) as e:
        logger.bind(dependency=name, error_type=type(e).__name__).warning("就緒檢查失敗")
        raise ServiceUnavailableError() from e
