from fastapi import APIRouter

from app.api.v1.endpoints.health import body_metric

health_router = APIRouter()
health_router.include_router(body_metric.router, prefix="/body-metrics", tags=["BodyMetrics"])


def register_routes(api_router: APIRouter) -> None:
    """掛載健康量測相關路由。"""
    api_router.include_router(health_router)
