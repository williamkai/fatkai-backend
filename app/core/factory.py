# app/core/factory.py
from fastapi import FastAPI

from app.api.v1.api import api_router
from app.core.config import settings
from app.core.exceptions.handler import register_exception_handlers
from app.core.setup.lifespan import lifespan
from app.core.setup.middleware import init_middlewares
from app.core.setup.monitoring import init_monitoring
from app.core.setup.routing import init_system_routes


def create_app() -> FastAPI:
    """
    FastAPI 應用程式工廠
    """
    init_monitoring()

    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        lifespan=lifespan,
        docs_url="/docs" if settings.MODE == "development" else None,
        redoc_url="/redoc" if settings.MODE == "development" else None,
    )

    init_middlewares(app)
    register_exception_handlers(app)
    init_system_routes(app)

    app.include_router(api_router, prefix=settings.API_V1_STR)

    return app
