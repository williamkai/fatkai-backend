from app.features.nutrition.schemas.food_recommendation_schema import FoodRecommendationResult


class RecommendFoodUseCase:
    """食物推薦：無狀態、唯讀，不寫入資料庫、不 commit。"""

    async def execute(self) -> FoodRecommendationResult:
        return FoodRecommendationResult()
