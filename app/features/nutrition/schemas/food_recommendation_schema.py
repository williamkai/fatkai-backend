from decimal import Decimal
from typing import Annotated, Self

from pydantic import AfterValidator, Field, PositiveInt, model_validator

from app.features.nutrition.constants import (
    RECOMMEND_BUNDLE_COUNT_DEFAULT,
    RECOMMEND_BUNDLE_COUNT_MAX,
    RECOMMEND_MAX_FILTER_ITEMS,
    RECOMMEND_MAX_SLOTS,
    RECOMMEND_MAX_TEMPLATES,
    RECOMMEND_POOL_SIZE_DEFAULT,
    RECOMMEND_POOL_SIZE_MAX,
    RECOMMEND_QUANTITY_DEFAULT,
    RECOMMEND_QUANTITY_MAX,
    RECOMMEND_SEED_MAX,
)
from app.features.nutrition.schemas._decimal_types import CaloriesApiDecimal, MacroApiDecimal
from app.shared.base_schema import AutoSchema
from app.shared.constants import Allergen, VendorChannel
from app.shared.numeric import ApiDecimal


def _dedupe[T](values: list[T]) -> list[T]:
    """篩選清單保留首次出現順序並去除重複。"""
    return list(dict.fromkeys(values))


_FilterIds = Annotated[list[PositiveInt], Field(max_length=RECOMMEND_MAX_FILTER_ITEMS), AfterValidator(_dedupe)]
_FilterChannels = Annotated[list[VendorChannel], Field(max_length=RECOMMEND_MAX_FILTER_ITEMS), AfterValidator(_dedupe)]
_FilterAllergens = Annotated[list[Allergen], Field(max_length=len(Allergen)), AfterValidator(_dedupe)]


def _validate_range_order(minimum: Decimal | None, maximum: Decimal | None) -> None:
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("min 不可大於 max")


# ──────────────────────────────────────────────
#  請求
# ──────────────────────────────────────────────


class CaloriesRange(AutoSchema):
    """[請求] 熱量範圍（kcal，整組 Bundle 的整包加總；min / max 皆可省略，省略即不限制）"""

    min: CaloriesApiDecimal | None = Field(None, ge=0, description="下限 (kcal)；省略代表不設下限", examples=[400])
    max: CaloriesApiDecimal | None = Field(None, ge=0, description="上限 (kcal)；省略代表不設上限", examples=[700])

    @model_validator(mode="after")
    def validate_order(self) -> Self:
        _validate_range_order(self.min, self.max)
        return self


class MacroRange(AutoSchema):
    """[請求] 三大營養素範圍（g，整組 Bundle 的整包加總；min / max 皆可省略，省略即不限制）"""

    min: MacroApiDecimal | None = Field(None, ge=0, description="下限 (g)；省略代表不設下限", examples=[30])
    max: MacroApiDecimal | None = Field(None, ge=0, description="上限 (g)；省略代表不設上限", examples=[60])

    @model_validator(mode="after")
    def validate_order(self) -> Self:
        _validate_range_order(self.min, self.max)
        return self


class NutrientRanges(AutoSchema):
    """[請求] Nutrient Range 集合；未設定的營養素完全不受限制"""

    calories: CaloriesRange | None = Field(default=None, description="熱量範圍")
    protein: MacroRange | None = Field(default=None, description="蛋白質範圍")
    fat: MacroRange | None = Field(default=None, description="脂肪範圍")
    carbohydrates: MacroRange | None = Field(default=None, description="碳水範圍")


class RecommendationSlot(AutoSchema):
    """[請求] Bundle Template 的一個位置（Slot）；每組 Bundle 在此位置放一個食物"""

    category_ids: _FilterIds = Field(
        default_factory=list,
        description=f"此位置只從這些食物分類選（最多 {RECOMMEND_MAX_FILTER_ITEMS} 個）；空陣列代表不限分類",
    )


class BundleTemplate(AutoSchema):
    """[請求] Bundle Template：Slot 的有序清單，描述一組搭配的形狀（例如主食加飲料）"""

    slots: list[RecommendationSlot] = Field(
        ..., min_length=1, max_length=RECOMMEND_MAX_SLOTS, description=f"位置清單（1～{RECOMMEND_MAX_SLOTS} 個）"
    )


class RecommendationFilters(AutoSchema):
    """[請求] 候選食物篩選；各清單最多 10 個，空陣列代表不篩選"""

    category_ids: _FilterIds = Field(default_factory=list, description="只推薦這些食物分類")
    exclude_category_ids: _FilterIds = Field(default_factory=list, description="排除這些食物分類")
    vendor_ids: _FilterIds = Field(default_factory=list, description="只推薦這些廠商販售的食物")
    exclude_vendor_ids: _FilterIds = Field(default_factory=list, description="排除這些廠商販售的食物")
    channels: _FilterChannels = Field(default_factory=list, description="只推薦這些通路類型的食物")
    exclude_channels: _FilterChannels = Field(default_factory=list, description="排除這些通路類型的食物")
    exclude_allergens: _FilterAllergens = Field(
        default_factory=list,
        description="排除含這些過敏原的食物（可一次排除全部過敏原）；過敏原未知（null）的食物一律排除",
    )


class FoodRecommendationRequest(AutoSchema):
    """[請求] 食物推薦：無狀態、唯讀，由呼叫端提供營養素範圍、搭配方式與篩選條件"""

    nutrient_ranges: NutrientRanges = Field(default_factory=NutrientRanges, description="營養素範圍")
    templates: list[BundleTemplate] = Field(
        ...,
        min_length=1,
        max_length=RECOMMEND_MAX_TEMPLATES,
        description=f"搭配方式（Bundle Template，1～{RECOMMEND_MAX_TEMPLATES} 個）",
    )
    filters: RecommendationFilters = Field(default_factory=RecommendationFilters, description="候選食物篩選")
    bundle_count: int = Field(
        RECOMMEND_BUNDLE_COUNT_DEFAULT, ge=1, le=RECOMMEND_BUNDLE_COUNT_MAX, description="推薦搭配組數"
    )
    pool_size: int = Field(
        RECOMMEND_POOL_SIZE_DEFAULT, ge=1, le=RECOMMEND_POOL_SIZE_MAX, description="每個 Slot 的候選池大小"
    )
    max_quantity: int = Field(
        RECOMMEND_QUANTITY_DEFAULT,
        ge=1,
        le=RECOMMEND_QUANTITY_MAX,
        description="每個食物最多購買幾包；預設 1。僅在只買 1 包湊不滿 bundle_count 組時，才會嘗試買 2 包以上",
    )
    seed: int | None = Field(
        None,
        ge=0,
        le=RECOMMEND_SEED_MAX,
        description="隨機種子；省略時由後端產生並隨回應回傳，傳入舊值可重現同一批結果",
    )


# ──────────────────────────────────────────────
#  回應
# ──────────────────────────────────────────────


class NutrientAmounts(AutoSchema):
    """[回應] 四種營養素的數值（熱量 kcal；蛋白質、脂肪、碳水 g）"""

    calories: ApiDecimal = Field(..., description="熱量 (kcal)")
    protein: ApiDecimal = Field(..., description="蛋白質 (g)")
    fat: ApiDecimal = Field(..., description="脂肪 (g)")
    carbohydrates: ApiDecimal = Field(..., description="碳水 (g)")


class RecommendationFoodCard(AutoSchema):
    """[回應] 食物卡：自帶顯示資訊，前端不必再查食物 API"""

    food_id: int = Field(..., description="食物 ID")
    name: str = Field(..., description="食物名稱")
    source_label: str | None = Field(default=None, description="來源標示（廠商與品牌）")
    image_url: str | None = Field(default=None, description="代表圖片網址")
    category_id: int | None = Field(default=None, description="食物分類 ID")
    category_name: str | None = Field(default=None, description="食物分類名稱")
    allergens: list[Allergen] | None = Field(default=None, description="過敏原代碼；null=未知，空陣列=來源標示無過敏原")
    serving_amount: ApiDecimal = Field(..., description="每份數量")
    serving_unit: str = Field(..., description="份量單位")
    total_servings: ApiDecimal = Field(..., description="包裝總份數（單包）")
    quantity: int = Field(..., ge=1, description="建議購買包數（Purchase Quantity）；Bundle 的 totals 已計入")
    package_nutrition: NutrientAmounts = Field(
        ..., description="單包的整包營養素（Package Nutrition = 每份 × 總份數）；購買總量為其 × quantity"
    )
    serving_nutrition: NutrientAmounts = Field(..., description="每份營養素，供只吃一部分時自行換算")


class RecommendationBundle(AutoSchema):
    """[回應] Recommendation Bundle：保證落在所有營養素範圍內的一組搭配"""

    template_index: int = Field(..., ge=0, description="對應請求 templates 的索引（從 0 起算）")
    items: list[RecommendationFoodCard] = Field(..., description="依 Slot 順序排列的食物卡")
    totals: NutrientAmounts = Field(..., description="整組搭配的整包營養素加總")


class RecommendationPool(AutoSchema):
    """[回應] Recommendation Pool：某個 Template 的某個 Slot 的候選食物（不要求單項達標）"""

    template_index: int = Field(..., ge=0, description="對應請求 templates 的索引（從 0 起算）")
    slot_index: int = Field(..., ge=0, description="對應該 Template slots 的索引（從 0 起算）")
    items: list[RecommendationFoodCard] = Field(..., description="候選食物卡；已剔除單品就超過任一 max 者")


class FoodRecommendationResult(AutoSchema):
    """[回應] 食物推薦結果"""

    seed: int = Field(..., ge=0, description="本次使用的隨機種子；傳回同值可重現同一批結果")
    bundles: list[RecommendationBundle] = Field(..., description="推薦搭配；找不到時為空陣列")
    pools: list[RecommendationPool] = Field(..., description="候選池，依 Template 與 Slot 分組")
    warnings: list[str] = Field(..., description="提示訊息（例如找不到合格搭配、搜尋被截斷）")
