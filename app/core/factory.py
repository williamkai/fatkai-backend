# app/core/factory.py
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.api.v1.api import api_router
from app.core.bootstrap import init_system_data
from app.core.config import settings
from app.core.exceptions.handler import register_exception_handlers
from app.core.utils.banner import print_banner
from app.core.utils.logger import setup_logging
from app.database.session import AsyncSessionLocal, check_db_connection, engine


def init_sentry() -> None:
    """初始化 Sentry 錯誤監控系統"""
    if settings.sentry.dsn and settings.MODE != "testing":
        logger.info("📡 Initializing Sentry...")
        sentry_sdk.init(
            dsn=settings.sentry.dsn,
            environment=settings.sentry.environment,
            traces_sample_rate=0.1,
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """"
    FastAPI 生命週期管理：
    1. 啟動時：檢查資料庫連線 -> 初始化系統資料
    2. 關閉時：關閉資料庫連線池
    """
    # --- [啟動階段 Startup] ---
    setup_logging()
    print_banner()
    logger.info(f"🚀 System starting up in {settings.MODE} mode...")

    init_sentry()

    # 檢查資料庫連線 & 執行初始化
    if await check_db_connection():
        logger.info("✅ Database connection successful!")

        # 🔥 [修正] 建立 Session 並傳入 init_system_data
        async with AsyncSessionLocal() as session:
            await init_system_data(session)

    else:
        logger.error("❌ Database connection FAILED! Please check your .env config.")

    yield  # 應用程式開始服務

    # --- [關閉階段 Shutdown] ---
    logger.info("🛑 System shutting down...")
    await engine.dispose()
    logger.info("👋 Database connection closed.")


def _setup_middlewares(app: FastAPI):
    """
    [內部函式] 專門負責掛載 Middleware
    將這些設定抽離，讓 create_app 更乾淨
    """
    print(f"DEBUG: BACKEND_CORS_ORIGINS = {settings.BACKEND_CORS_ORIGINS}")
    print(f"DEBUG: Type = {type(settings.BACKEND_CORS_ORIGINS)}")

    # 1. CORS 設定
    if settings.BACKEND_CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[str(origin) for origin in settings.BACKEND_CORS_ORIGINS],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # 2. No-Cache Header 設定
    # 強制瀏覽器不要快取 API 回應，避免前後端資料不一致
    @app.middleware("http")
    async def add_no_cache_header(request: Request, call_next):
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        })
        return response


def create_app() -> FastAPI:
    """
    建立並設定 FastAPI 應用程式實例
    """
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
        lifespan=lifespan,
        docs_url="/docs" if settings.MODE == "development" else None,
        redoc_url="/redoc" if settings.MODE == "development" else None,

        openapi_tags=[
            {"name": "Auth", "description": "認證與授權相關 API"},
        ],
    )

    # 1. 設定 Middleware (CORS, No-Cache...)
    _setup_middlewares(app)

    # 2. 註冊全域錯誤處理器
    register_exception_handlers(app)

    # 3. 註冊 API 路由
    app.include_router(api_router, prefix=settings.API_V1_STR)

    # 4. 註冊基礎路由 (Health Check)
    @app.get("/", include_in_schema=False)
    @app.get("/index", include_in_schema=False)
    async def index_page():
        return f"Welcome to {settings.PROJECT_NAME}."

    @app.get("/health", tags=["Health"])
    async def health_check():
        return {"status": "ok", "app": settings.PROJECT_NAME, "mode": settings.MODE}

    return app
