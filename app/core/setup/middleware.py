from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response

from app.core.config import settings
from app.core.setup.sql_debug import is_sql_debug_enabled, sql_query_count_middleware


def init_middlewares(app: FastAPI) -> None:
    if not settings.BACKEND_CORS_ORIGINS and settings.MODE == "production":
        raise ValueError("🚨 生產環境中 BACKEND_CORS_ORIGINS 不能為空，請檢查環境變數設定！")

    if settings.BACKEND_CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[str(origin).rstrip("/") for origin in settings.BACKEND_CORS_ORIGINS],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    async def add_no_cache_header(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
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

    app.middleware("http")(add_no_cache_header)

    if is_sql_debug_enabled():
        app.middleware("http")(sql_query_count_middleware)
