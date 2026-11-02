from fastapi import APIRouter

from app.api.v1.endpoints.admin.restaurant import meal_session, meal_session_item, menu_item, restaurant_settings

# 掛在 admin_router 的 /restaurant 之下；superuser guard 由 admin_router 統一套用
restaurant_admin_router = APIRouter()
restaurant_admin_router.include_router(menu_item.router, prefix="/menu-items", tags=["Admin - Restaurant Menu Items"])
restaurant_admin_router.include_router(
    meal_session.router, prefix="/sessions", tags=["Admin - Restaurant Meal Sessions"]
)
restaurant_admin_router.include_router(
    meal_session_item.router,
    prefix="/sessions/{meal_session_id}/items",
    tags=["Admin - Restaurant Meal Session Items"],
)
restaurant_admin_router.include_router(
    restaurant_settings.router, prefix="/settings", tags=["Admin - Restaurant Settings"]
)
