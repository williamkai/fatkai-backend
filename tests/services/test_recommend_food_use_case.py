from decimal import Decimal

import pytest

from app.features.nutrition.schemas.food_recommendation_schema import FoodRecommendationRequest
from app.features.nutrition.use_cases.recommend_food import RecommendFoodUseCase

_REQUEST = FoodRecommendationRequest.model_validate({"templates": [{"slots": [{}, {}]}]})


@pytest.mark.unit
async def test_execute_given_fake_data_will_sum_package_totals_with_decimal() -> None:
    result = await RecommendFoodUseCase().execute(_REQUEST)

    bundle = result.bundles[0]
    assert bundle.totals.protein == sum((c.package_nutrition.protein for c in bundle.items), Decimal("0"))
    for card in bundle.items:
        assert card.package_nutrition.calories == card.serving_nutrition.calories * card.total_servings


@pytest.mark.unit
async def test_execute_given_seed_will_echo_and_given_none_will_generate() -> None:
    use_case = RecommendFoodUseCase()
    seeded = FoodRecommendationRequest.model_validate({**_REQUEST.model_dump(mode="json"), "seed": 7})

    assert (await use_case.execute(seeded)).seed == 7
    assert (await use_case.execute(_REQUEST)).seed >= 0
