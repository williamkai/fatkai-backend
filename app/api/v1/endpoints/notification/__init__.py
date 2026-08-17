from fastapi import APIRouter

from app.api.v1.endpoints.notification import subscription

notification_router = APIRouter()
notification_router.include_router(subscription.router, prefix="/notifications/subscriptions", tags=["Notification"])


def register_routes(api_router: APIRouter) -> None:
    """掛載推播通知相關路由。"""
    api_router.include_router(notification_router)
