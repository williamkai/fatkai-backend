from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response
from starlette.types import ASGIApp

from app.core.config import settings
from app.core.setup.sql_debug import is_sql_debug_enabled, sql_query_count_middleware


class CorsOuterFastAPI(FastAPI):
    """將 CORS 包在整個 middleware stack 最外層。

    `add_middleware` 加入的 CORS 位於 `ServerErrorMiddleware` 內側，未處理例外的 500 回應
    不會經過 CORS，跨 origin 前端會把它誤判為 CORS 失敗而讀不到錯誤 envelope。
    """

    def build_middleware_stack(self) -> ASGIApp:
        stack = super().build_middleware_stack()
        if not settings.BACKEND_CORS_ORIGINS:
            return stack
        return CORSMiddleware(
            stack,
            allow_origins=[str(origin).rstrip("/") for origin in settings.BACKEND_CORS_ORIGINS],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )


def init_middlewares(app: FastAPI) -> None:
    if not settings.BACKEND_CORS_ORIGINS and settings.MODE == "production":
        raise ValueError("🚨 生產環境中 BACKEND_CORS_ORIGINS 不能為空，請檢查環境變數設定！")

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
