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
    if settings.sentry.dsn and settings.MODE != "testing":
        logger.info("📡 Initializing Sentry...")
        sentry_sdk.init(
            dsn=settings.sentry.dsn,
            environment=settings.MODE,
            traces_sample_rate=1.0 if settings.MODE == "development" else 0.1,
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:

    print_banner()
    logger.info(f"🚀 System starting up in {settings.MODE} mode...")
    logger.info(f"🔗 Server Base URL: {settings.server.base_url}")

    if await check_db_connection():
        logger.info("✅ Database connection successful!")
        async with AsyncSessionLocal() as session:
            await init_system_data(session)
    else:
        logger.error("❌ Database connection FAILED! Please check your .env config.")

    yield
    logger.info("🛑 System shutting down...")
    await engine.dispose()
    logger.info("👋 Database connection closed.")


def _setup_middlewares(app: FastAPI):
    if settings.BACKEND_CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[str(origin).rstrip("/") for origin in settings.BACKEND_CORS_ORIGINS],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def add_no_cache_header(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(settings.API_V1_STR):
            response.headers.update(
                {
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "Pragma": "no-cache",
                    "Expires": "0",
                }
            )
        return response


def create_app() -> FastAPI:
    setup_logging()
    init_sentry()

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

    _setup_middlewares(app)

    register_exception_handlers(app)

    app.include_router(api_router, prefix=settings.API_V1_STR)

    @app.get("/", include_in_schema=False)
    @app.get("/index", include_in_schema=False)
    async def index_page():
        return f"Welcome to {settings.PROJECT_NAME}."

    @app.get("/health", tags=["Health"])
    async def health_check():
        return {"status": "ok", "app": settings.PROJECT_NAME, "mode": settings.MODE}

    return app
