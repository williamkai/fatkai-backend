from fastapi import APIRouter

from app.api.v1.endpoints.nutrition import (
    diet_log,
    food_category,
    food_item,
    food_recommendation,
    food_recommendation_blocklist,
    food_vendor,
)

nutrition_router = APIRouter()
nutrition_router.include_router(food_item.router, prefix="/food-items", tags=["FoodItems"])
nutrition_router.include_router(food_vendor.router, prefix="/food-vendors", tags=["FoodVendors"])
nutrition_router.include_router(food_category.router, prefix="/food-categories", tags=["FoodCategories"])
nutrition_router.include_router(
    food_recommendation.router, prefix="/food-recommendations", tags=["FoodRecommendations"]
)
nutrition_router.include_router(
    food_recommendation_blocklist.router,
    prefix="/food-recommendations/blocklist",
    tags=["FoodRecommendationBlocklist"],
)
nutrition_router.include_router(diet_log.router, prefix="/diet-logs", tags=["DietLogs"])


def register_routes(api_router: APIRouter) -> None:
    """掛載營養相關路由（食物庫、飲食紀錄）。"""
    api_router.include_router(nutrition_router)
