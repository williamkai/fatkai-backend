import secrets
from decimal import Decimal

from app.features.nutrition.constants import PLACES_CALORIES, PLACES_MACROS, RECOMMEND_SEED_MAX
from app.features.nutrition.schemas.food_recommendation_schema import (
    FoodRecommendationRequest,
    FoodRecommendationResult,
    NutrientAmounts,
    RecommendationBundle,
    RecommendationFoodCard,
    RecommendationPool,
)
from app.shared.numeric import decimal_round, to_decimal

_FAKE_WARNING = "目前為固定範例資料，尚未依請求條件運算"


class RecommendFoodUseCase:
    """食物推薦：無狀態、唯讀，不寫入資料庫、不 commit。"""

    async def execute(self, request: FoodRecommendationRequest) -> FoodRecommendationResult:
        seed = request.seed if request.seed is not None else secrets.randbelow(RECOMMEND_SEED_MAX + 1)
        cards = [
            self._fake_card(1, "鮪魚飯糰", "120.00", "1.00", self._amounts("180", "6.5", "3.2", "32")),
            self._fake_card(2, "無糖豆漿", "300.00", "2.00", self._amounts("70", "6", "3.5", "2")),
        ]
        bundle = RecommendationBundle(template_index=0, items=cards, totals=self._sum_package(cards))
        pools = [
            RecommendationPool(template_index=0, slot_index=index, items=[card]) for index, card in enumerate(cards)
        ]
        return FoodRecommendationResult(seed=seed, bundles=[bundle], pools=pools, warnings=[_FAKE_WARNING])

    # ─────────────────────────────────────────────────────────────────────────────
    # 私有方法
    # ─────────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _amounts(calories: str, protein: str, fat: str, carbohydrates: str) -> NutrientAmounts:
        """依各欄位 DB 精度建立營養素數值（Decimal 路徑）。"""
        return NutrientAmounts(
            calories=decimal_round(to_decimal(calories), PLACES_CALORIES),
            protein=decimal_round(to_decimal(protein), PLACES_MACROS),
            fat=decimal_round(to_decimal(fat), PLACES_MACROS),
            carbohydrates=decimal_round(to_decimal(carbohydrates), PLACES_MACROS),
        )

    @staticmethod
    def _fake_card(
        food_id: int, name: str, serving_amount: str, total_servings: str, per_serving: NutrientAmounts
    ) -> RecommendationFoodCard:
        """以每份營養素與總份數組出食物卡，整包 = 每份 × 總份數（Decimal 路徑）。"""
        servings = to_decimal(total_servings)
        package = NutrientAmounts(
            calories=decimal_round(per_serving.calories * servings, PLACES_CALORIES),
            protein=decimal_round(per_serving.protein * servings, PLACES_MACROS),
            fat=decimal_round(per_serving.fat * servings, PLACES_MACROS),
            carbohydrates=decimal_round(per_serving.carbohydrates * servings, PLACES_MACROS),
        )
        return RecommendationFoodCard(
            food_id=food_id,
            name=name,
            source_label="全家｜全家",
            image_url=None,
            category_id=None,
            category_name=None,
            allergens=None,
            serving_amount=to_decimal(serving_amount),
            serving_unit="g",
            total_servings=servings,
            package_nutrition=package,
            serving_nutrition=per_serving,
        )

    @staticmethod
    def _sum_package(cards: list[RecommendationFoodCard]) -> NutrientAmounts:
        """加總各食物卡的整包營養素。"""
        zero = Decimal("0")
        return NutrientAmounts(
            calories=decimal_round(sum((c.package_nutrition.calories for c in cards), zero), PLACES_CALORIES),
            protein=decimal_round(sum((c.package_nutrition.protein for c in cards), zero), PLACES_MACROS),
            fat=decimal_round(sum((c.package_nutrition.fat for c in cards), zero), PLACES_MACROS),
            carbohydrates=decimal_round(sum((c.package_nutrition.carbohydrates for c in cards), zero), PLACES_MACROS),
        )
