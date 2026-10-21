from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, FoodRecommendationRateLimitDep, RecommendFoodUseCaseDep, require_module
from app.api.v1.docs.nutrition import food_recommendation as food_recommendation_doc
from app.features.nutrition.schemas.food_recommendation_schema import (
    FoodRecommendationRequest,
    FoodRecommendationResult,
)
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FOOD_RECOMMENDATION))])


@router.post(
    "",
    response_model=ResponseSchema[FoodRecommendationResult],
    summary=food_recommendation_doc.RECOMMEND_SUMMARY,
    description=food_recommendation_doc.RECOMMEND_DESC,
    responses=food_recommendation_doc.RECOMMEND_RESPONSES,
)
async def recommend_food(
    data: FoodRecommendationRequest,
    use_case: RecommendFoodUseCaseDep,
    current_user: CurrentUser,
    _rate_limit: FoodRecommendationRateLimitDep,
) -> ResponseSchema[FoodRecommendationResult]:
    result = await use_case.execute(data, current_user.user_id)
    return ResponseSchema[FoodRecommendationResult](data=result)
