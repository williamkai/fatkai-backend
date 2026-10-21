import asyncio
import secrets
import time
from collections.abc import Callable, Sequence

from app.features.nutrition.constants import RECOMMEND_MAX_NODES, RECOMMEND_SEED_MAX, RECOMMEND_TIMEOUT_SECONDS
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
    RecommendationPool,
)
from app.features.nutrition.utils.recommendation_engine import (
    Candidate,
    EngineResult,
    NutrientValues,
    PoolOutcome,
    RangeBounds,
    RangeValues,
    SearchLimits,
    build_candidate,
    build_pools,
    recommend_template,
    sum_package,
)
from app.shared.constants import Allergen

_SlotCategories = frozenset[int] | None  # None 代表此 Slot 不限分類


class RecommendFoodUseCase:
    """食物推薦：無狀態、唯讀，不寫入資料庫、不 commit。

    支援最多 3 個 Template、每個最多 3 個 Slot；`bundle_count` 對每個 Template 各自生效。
    Pool 依 (Template, Slot) 分組、以 seed 另用獨立亂數抽取，不影響 Bundle；與 Bundle 共用同一個 deadline。
    引擎是純同步運算，在 worker thread 執行以免占住事件迴圈；thread 內不碰 AsyncSession，
    資料庫查詢與 Pydantic 轉換都留在 thread 外。運算保險（節點數上限、牆鐘逾時）數字見 constants，
    時鐘可注入（預設 time.monotonic）。
    """

    def __init__(
        self,
        food_item_repo: FoodItemRepository,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.food_item_repo = food_item_repo
        self.clock = clock
        self.max_nodes = RECOMMEND_MAX_NODES
        self.timeout_seconds = RECOMMEND_TIMEOUT_SECONDS

    async def execute(self, request: FoodRecommendationRequest, user_id: int | None = None) -> FoodRecommendationResult:
        """user_id 給定時套用該使用者的 Recommendation Blocklist；None 代表不套用（僅限無使用者情境）。"""
        seed = request.seed if request.seed is not None else secrets.randbelow(RECOMMEND_SEED_MAX + 1)
        slot_categories = self._slot_categories(request)
        criteria = self._to_filter(request, slot_categories, user_id)
        foods = await self.food_item_repo.list_recommendation_candidates(criteria)
        unknown_excluded = (
            await self.food_item_repo.count_allergen_unknown_excluded(criteria) if criteria.exclude_allergens else 0
        )
        candidates = [self._to_candidate(food) for food in foods]
        by_id = {c.food_id: (food, c) for food, c in zip(foods, candidates, strict=True)}
        ranges = self._to_range_values(request.nutrient_ranges)
        bundles: list[RecommendationBundle] = []
        warnings = self._allergen_warnings(unknown_excluded)
        templates = [
            [self._slot_candidates(foods, candidates, include) for include in categories]
            for categories in slot_categories
        ]
        outcomes, pool_outcome = await asyncio.to_thread(
            self._solve_templates,
            templates,
            ranges,
            request.bundle_count,
            request.pool_size,
            seed,
            request.max_quantity,
        )
        for index, outcome in enumerate(outcomes):
            # 單一 Template 平常不加前綴；但找不到任何搭配時要指認是哪個 Template
            prefix = f"Template {index}：" if len(slot_categories) > 1 or not outcome.bundles else ""
            warnings.extend(f"{prefix}{message}" for message in outcome.warnings)
            bundles.extend(
                self._to_bundle(index, food_ids, quantities, by_id)
                for food_ids, quantities in zip(outcome.bundles, outcome.quantities, strict=True)
            )
        warnings.extend(pool_outcome.warnings)
        pools = [
            RecommendationPool(
                template_index=template_index,
                slot_index=slot_index,
                items=[self._to_card(*by_id[food_id]) for food_id in food_ids],
            )
            for (template_index, slot_index), food_ids in pool_outcome.pools.items()
        ]
        return FoodRecommendationResult(seed=seed, bundles=bundles, pools=pools, warnings=warnings)

    # ─────────────────────────────────────────────────────────────────────────────
    # 私有方法
    # ─────────────────────────────────────────────────────────────────────────────

    def _solve_templates(  # noqa: PLR0913 皆為 thread 內運算所需的請求參數
        self,
        templates: list[list[list[Candidate]]],
        ranges: RangeValues,
        bundle_count: int,
        pool_size: int,
        seed: int,
        max_quantity: int,
    ) -> tuple[list[EngineResult], PoolOutcome]:
        """在 worker thread 執行（純運算，無 DB）。逾時 deadline 於 thread 開始時設定，所有 Template 與 Pool 共用；
        節點數上限則每個 Template 各自計算（確定性）。Pool 在全部 Bundle 之後抽取，剩餘預算不足時只回已完成部分。"""
        deadline = self.clock() + self.timeout_seconds
        limits = SearchLimits(max_nodes=self.max_nodes, deadline=deadline, clock=self.clock)
        # recommend_template 進入時會檢查 deadline：逾時後的 Template 直接得到空結果加逾時提示，不再展開
        outcomes = [
            recommend_template(
                slots, ranges, bundle_count, self._template_seed(seed, index), limits=limits, max_quantity=max_quantity
            )
            for index, slots in enumerate(templates)
        ]
        return outcomes, build_pools(templates, ranges, pool_size, seed, limits)

    @staticmethod
    def _template_seed(seed: int, template_index: int) -> int:
        """每個 Template 用各自的亂數序列，結果不受其他 Template 影響；第 0 個維持原 seed。"""
        return seed + template_index * (RECOMMEND_SEED_MAX + 1)

    @staticmethod
    def _slot_categories(request: FoodRecommendationRequest) -> list[list[_SlotCategories]]:
        """每個 Template 的每個 Slot 的分類包含條件；Slot 與 filters 的分類需同時成立，故取交集。"""
        global_ids = set(request.filters.category_ids)
        result: list[list[_SlotCategories]] = []
        for template in request.templates:
            slots: list[_SlotCategories] = []
            for slot in template.slots:
                include_sets = [ids for ids in (global_ids, set(slot.category_ids)) if ids]
                slots.append(frozenset(set.intersection(*include_sets)) if include_sets else None)
            result.append(slots)
        return result

    @staticmethod
    def _to_filter(
        request: FoodRecommendationRequest, slot_categories: list[list[_SlotCategories]], user_id: int | None
    ) -> RecommendationCandidateFilter:
        """全部 Slot 只查一次：分類包含條件取各 Slot 的聯集（任一 Slot 不限分類就不限），再於記憶體依 Slot 分配。"""
        filters = request.filters
        every_slot = [include for slots in slot_categories for include in slots]
        restricted = [include for include in every_slot if include is not None]
        return RecommendationCandidateFilter(
            include_category_ids=None if len(restricted) < len(every_slot) else frozenset().union(*restricted),
            exclude_category_ids=frozenset(filters.exclude_category_ids),
            vendor_ids=frozenset(filters.vendor_ids),
            exclude_vendor_ids=frozenset(filters.exclude_vendor_ids),
            channels=frozenset(c.value for c in filters.channels),
            exclude_channels=frozenset(c.value for c in filters.exclude_channels),
            exclude_allergens=frozenset(a.value for a in filters.exclude_allergens),
            blocked_by_user_id=user_id,
        )

    @staticmethod
    def _slot_candidates(
        foods: Sequence[FoodItem], candidates: list[Candidate], include: _SlotCategories
    ) -> list[Candidate]:
        """依 Slot 的分類條件從共用候選中分配；食物沒有分類（NULL）時，只有不限分類的 Slot 能取用。"""
        return [c for food, c in zip(foods, candidates, strict=True) if include is None or food.category_id in include]

    @staticmethod
    def _to_bundle(
        template_index: int,
        food_ids: tuple[int, ...],
        quantities: tuple[int, ...],
        by_id: dict[int, tuple[FoodItem, Candidate]],
    ) -> RecommendationBundle:
        """依引擎給的購買包數重建候選（與引擎同一個 build_candidate，數值一致），食物卡與 totals 共用。"""
        purchased = [
            (by_id[food_id][0], RecommendFoodUseCase._with_quantity(by_id[food_id][1], quantity))
            for food_id, quantity in zip(food_ids, quantities, strict=True)
        ]
        return RecommendationBundle(
            template_index=template_index,
            items=[RecommendFoodUseCase._to_card(food, candidate) for food, candidate in purchased],
            totals=RecommendFoodUseCase._to_amounts(sum_package([candidate for _, candidate in purchased])),
        )

    @staticmethod
    def _with_quantity(candidate: Candidate, quantity: int) -> Candidate:
        return build_candidate(candidate.food_id, candidate.serving, candidate.total_servings, quantity)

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
        """食物卡的單包與每份營養素取自候選；購買包數 quantity > 1 時，totals 以多包加總。"""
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
            quantity=candidate.quantity,
            package_nutrition=RecommendFoodUseCase._to_amounts(
                build_candidate(candidate.food_id, candidate.serving, candidate.total_servings).package
            ),
            serving_nutrition=RecommendFoodUseCase._to_amounts(candidate.serving),
        )
