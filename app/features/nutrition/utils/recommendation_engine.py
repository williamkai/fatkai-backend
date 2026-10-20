"""食物推薦引擎（單一 Template、單一 Slot）：純函式，無 DB、無 async。

流程：整包營養素 → 範圍過濾 → 評分 → 候選帶 → 以 seed 在帶內抽樣。
所有營養素數值走 Decimal 路徑；亂數只來自本次呼叫專屬的 `random.Random(seed)`。
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.features.nutrition.constants import (
    PLACES_CALORIES,
    PLACES_MACROS,
    RECOMMEND_BAND_PERCENT,
    RECOMMEND_PROTEIN_WEIGHT,
)
from app.shared.numeric import decimal_round, to_decimal

_ZERO = Decimal("0")
_TWO = Decimal("2")
_EMPTY_WARNING = "沒有任何食物的整包營養素同時落在所有營養素範圍內，請放寬範圍"


@dataclass(frozen=True, slots=True)
class NutrientValues:
    """四種營養素數值（熱量 kcal；蛋白質、脂肪、碳水 g）。"""

    calories: Decimal
    protein: Decimal
    fat: Decimal
    carbohydrates: Decimal


@dataclass(frozen=True, slots=True)
class RangeBounds:
    """單一營養素的範圍；None 代表該側不設限。"""

    minimum: Decimal | None = None
    maximum: Decimal | None = None


@dataclass(frozen=True, slots=True)
class RangeValues:
    """四種營養素的範圍。"""

    calories: RangeBounds = RangeBounds()
    protein: RangeBounds = RangeBounds()
    fat: RangeBounds = RangeBounds()
    carbohydrates: RangeBounds = RangeBounds()


@dataclass(frozen=True, slots=True)
class Candidate:
    """推薦候選：整包營養素只在建立時算一次，過濾、評分、食物卡、totals 共用。"""

    food_id: int
    serving: NutrientValues
    total_servings: Decimal
    package: NutrientValues


@dataclass(frozen=True, slots=True)
class EngineResult:
    """引擎結果：bundles 每個元素是依 Slot 順序的 food_id。"""

    bundles: tuple[tuple[int, ...], ...]
    warnings: tuple[str, ...]


def build_candidate(food_id: int, serving: NutrientValues, total_servings: Decimal) -> Candidate:
    """每份營養素乘以包裝總份數，熱量取 1 位、三大營養素取 2 位（ROUND_HALF_UP）。"""
    servings = to_decimal(total_servings)
    package = NutrientValues(
        calories=decimal_round(to_decimal(serving.calories) * servings, PLACES_CALORIES),
        protein=decimal_round(to_decimal(serving.protein) * servings, PLACES_MACROS),
        fat=decimal_round(to_decimal(serving.fat) * servings, PLACES_MACROS),
        carbohydrates=decimal_round(to_decimal(serving.carbohydrates) * servings, PLACES_MACROS),
    )
    return Candidate(food_id=food_id, serving=serving, total_servings=servings, package=package)


def sum_package(candidates: Sequence[Candidate]) -> NutrientValues:
    """加總多個候選的整包營養素（單 Slot 時等於該候選的 package）。"""
    return NutrientValues(
        calories=decimal_round(sum((c.package.calories for c in candidates), _ZERO), PLACES_CALORIES),
        protein=decimal_round(sum((c.package.protein for c in candidates), _ZERO), PLACES_MACROS),
        fat=decimal_round(sum((c.package.fat for c in candidates), _ZERO), PLACES_MACROS),
        carbohydrates=decimal_round(sum((c.package.carbohydrates for c in candidates), _ZERO), PLACES_MACROS),
    )


def recommend_single_slot(
    candidates: Sequence[Candidate], ranges: RangeValues, bundle_count: int, seed: int
) -> EngineResult:
    """單 Slot 推薦：每個 Bundle 一個食物，且 Bundle 互不相同（每個食物至多出現一次）。"""
    qualified = sorted(
        (c for c in candidates if _within_ranges(c.package, ranges)),
        key=lambda c: c.food_id,
    )
    if not qualified:
        return EngineResult(bundles=(), warnings=(_EMPTY_WARNING,))
    band = sorted(qualified, key=lambda c: (_score(c.package, ranges), c.food_id))[: _band_width(len(qualified))]
    picked = random.Random(seed).sample(band, min(bundle_count, len(band)))  # noqa: S311 推薦抽樣非密碼學用途
    warnings: tuple[str, ...] = ()
    if len(picked) < bundle_count:
        warnings = (f"符合條件的候選帶只有 {len(band)} 個食物，僅回傳 {len(picked)} 組搭配（要求 {bundle_count} 組）",)
    return EngineResult(bundles=tuple((c.food_id,) for c in picked), warnings=warnings)


def _band_width(qualified_count: int) -> int:
    """候選帶寬 = ceil(N × 30%)，至少 1。"""
    return max(1, (qualified_count * RECOMMEND_BAND_PERCENT + 99) // 100)


def _pairs(values: NutrientValues, ranges: RangeValues) -> list[tuple[Decimal, Decimal, RangeBounds]]:
    """(權重, 數值, 範圍)；蛋白質權重較高。"""
    weights = Decimal(RECOMMEND_PROTEIN_WEIGHT)
    one = Decimal("1")
    return [
        (one, values.calories, ranges.calories),
        (weights, values.protein, ranges.protein),
        (one, values.fat, ranges.fat),
        (one, values.carbohydrates, ranges.carbohydrates),
    ]


def _within_ranges(values: NutrientValues, ranges: RangeValues) -> bool:
    """整包值需落在所有已設的 min / max 內（含邊界）。"""
    for _, value, bounds in _pairs(values, ranges):
        if bounds.minimum is not None and value < bounds.minimum:
            return False
        if bounds.maximum is not None and value > bounds.maximum:
            return False
    return True


def _score(values: NutrientValues, ranges: RangeValues) -> Decimal:
    """加權偏差總和，越低越好；只計有設範圍的營養素，全部未設則為 0。"""
    return sum((weight * _deviation(value, bounds) for weight, value, bounds in _pairs(values, ranges)), _ZERO)


def _deviation(value: Decimal, bounds: RangeBounds) -> Decimal:
    """雙邊：區間中心 0、邊緣 1；單邊：以該界限為錨點（偏好接近界限）；皆未設不計分。"""
    low, high = bounds.minimum, bounds.maximum
    if low is not None and high is not None:
        if high == low:
            return _ZERO
        return abs(value - (low + high) / _TWO) / ((high - low) / _TWO)
    anchor = low if low is not None else high
    if anchor is None or anchor == _ZERO:
        return _ZERO
    return abs(value - anchor) / anchor
