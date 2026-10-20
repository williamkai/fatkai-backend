import secrets

from app.core.exceptions import UnsupportedRequestError
from app.features.nutrition.constants import RECOMMEND_SEED_MAX
from app.features.nutrition.labels import build_source_label
from app.features.nutrition.models import FoodItem
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.repositories.food_item_repo import RecommendationCandidateFilter
from app.features.nutrition.schemas.food_recommendation_schema import (
    CaloriesRange,
    FoodRecommendationRequest,
    FoodRecommendationResult,
    MacroRange,
    NutrientAmounts,
    NutrientRanges,
    RecommendationBundle,
    RecommendationFoodCard,
)
from app.features.nutrition.utils.recommendation_engine import (
    Candidate,
    NutrientValues,
    RangeBounds,
    RangeValues,
    build_candidate,
    recommend_single_slot,
    sum_package,
)
from app.shared.constants import Allergen


class RecommendFoodUseCase:
    """食物推薦：無狀態、唯讀，不寫入資料庫、不 commit。

    目前只支援 1 個 Template、1 個 Slot；其餘形狀在查詢前回 422。
    Pool 屬後續切片，目前回空陣列。
    """

    def __init__(self, food_item_repo: FoodItemRepository) -> None:
        self.food_item_repo = food_item_repo

    async def execute(self, request: FoodRecommendationRequest) -> FoodRecommendationResult:
        self._ensure_supported(request)
        seed = request.seed if request.seed is not None else secrets.randbelow(RECOMMEND_SEED_MAX + 1)
        criteria = self._to_filter(request)
        foods = await self.food_item_repo.list_recommendation_candidates(criteria)
        unknown_excluded = (
            await self.food_item_repo.count_allergen_unknown_excluded(criteria) if criteria.exclude_allergens else 0
        )
        candidates = [self._to_candidate(food) for food in foods]
        outcome = recommend_single_slot(
            candidates, self._to_range_values(request.nutrient_ranges), request.bundle_count, seed
        )
        by_id = {c.food_id: (food, c) for food, c in zip(foods, candidates, strict=True)}
        bundles = [
            RecommendationBundle(
                template_index=0,
                items=[self._to_card(*by_id[food_id]) for food_id in food_ids],
                totals=self._to_amounts(sum_package([by_id[food_id][1] for food_id in food_ids])),
            )
            for food_ids in outcome.bundles
        ]
        warnings = [*self._allergen_warnings(unknown_excluded), *outcome.warnings]
        return FoodRecommendationResult(seed=seed, bundles=bundles, pools=[], warnings=warnings)

    # ─────────────────────────────────────────────────────────────────────────────
    # 私有方法
    # ─────────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _ensure_supported(request: FoodRecommendationRequest) -> None:
        """尚未支援的形狀必須明確拒絕，不可默默忽略。"""
        if len(request.templates) != 1 or len(request.templates[0].slots) != 1:
            raise UnsupportedRequestError("目前僅支援 1 個 Template、1 個 Slot；多 Template 與多 Slot 於後續版本支援")

    @staticmethod
    def _to_filter(request: FoodRecommendationRequest) -> RecommendationCandidateFilter:
        """請求篩選轉為 Repository 條件；Slot 與 filters 的分類包含條件需同時成立，故取交集。"""
        filters = request.filters
        include_sets = [set(ids) for ids in (filters.category_ids, request.templates[0].slots[0].category_ids) if ids]
        return RecommendationCandidateFilter(
            include_category_ids=frozenset(set.intersection(*include_sets)) if include_sets else None,
            exclude_category_ids=frozenset(filters.exclude_category_ids),
            vendor_ids=frozenset(filters.vendor_ids),
            exclude_vendor_ids=frozenset(filters.exclude_vendor_ids),
            channels=frozenset(c.value for c in filters.channels),
            exclude_channels=frozenset(c.value for c in filters.exclude_channels),
            exclude_allergens=frozenset(a.value for a in filters.exclude_allergens),
        )

    @staticmethod
    def _allergen_warnings(unknown_excluded: int) -> list[str]:
        if unknown_excluded <= 0:
            return []
        return [f"有 {unknown_excluded} 個食物因過敏原資料未知，已依排除過敏原的條件一併排除"]

    @staticmethod
    def _to_candidate(food: FoodItem) -> Candidate:
        """ORM 轉為不含 Session 的值物件；整包營養素只在此建立一次。"""
        serving = NutrientValues(food.calories, food.protein, food.fat, food.carbohydrates)
        return build_candidate(food.id, serving, food.total_servings)

    @staticmethod
    def _to_range_values(ranges: NutrientRanges) -> RangeValues:
        def bounds(item: CaloriesRange | MacroRange | None) -> RangeBounds:
            return RangeBounds() if item is None else RangeBounds(item.min, item.max)

        return RangeValues(
            calories=bounds(ranges.calories),
            protein=bounds(ranges.protein),
            fat=bounds(ranges.fat),
            carbohydrates=bounds(ranges.carbohydrates),
        )

    @staticmethod
    def _to_amounts(values: NutrientValues) -> NutrientAmounts:
        return NutrientAmounts(
            calories=values.calories, protein=values.protein, fat=values.fat, carbohydrates=values.carbohydrates
        )

    @staticmethod
    def _to_card(food: FoodItem, candidate: Candidate) -> RecommendationFoodCard:
        """食物卡的整包與每份營養素直接取自候選（與過濾、評分、totals 同一份數值）。"""
        vendor_names = [v.name for v in food.vendors if v.is_active and v.deleted_at is None]
        return RecommendationFoodCard(
            food_id=food.id,
            name=food.name,
            source_label=build_source_label(vendor_names, food.brand),
            image_url=food.image_url,
            category_id=food.category_id,
            category_name=food.category_name,
            allergens=[Allergen(a) for a in food.allergens] if food.allergens is not None else None,
            serving_amount=food.serving_amount,
            serving_unit=food.serving_unit,
            total_servings=candidate.total_servings,
            package_nutrition=RecommendFoodUseCase._to_amounts(candidate.package),
            serving_nutrition=RecommendFoodUseCase._to_amounts(candidate.serving),
        )
