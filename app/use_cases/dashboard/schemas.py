from datetime import date

from pydantic import Field, computed_field

from app.features.nutrition.schemas.diet_log_schema import DietLogRead
from app.shared.base_schema import AutoSchema
from app.shared.constants import MealType
from app.shared.numeric import ApiDecimal


class MacroDetail(AutoSchema):
    """單一營養素的詳細狀態"""

    target: ApiDecimal = Field(..., description="目標值 (g 或 kcal)", examples=[2000.0])
    consumed: ApiDecimal = Field(..., description="已攝取 (g 或 kcal)", examples=[1500.0])
    remaining: ApiDecimal = Field(..., description="剩餘額度 (若小於0代表超標)", examples=[500.0])
    is_excess: bool = Field(..., description="是否超標", examples=[False])


class NutritionTargetComparison(AutoSchema):
    """營養目標與實際攝取對比；目標值優先取 BodyMetric 的 target_calories，其次 tdee（無兩者才為 null）"""

    calories: MacroDetail = Field(..., description="總熱量狀態")
    protein: MacroDetail = Field(..., description="蛋白質狀態")
    fat: MacroDetail = Field(..., description="脂肪狀態")
    carbs: MacroDetail = Field(..., description="碳水化合物狀態")


class MealGroupSummary(AutoSchema):
    """各餐別飲食紀錄與熱量小計"""

    meal_type: MealType = Field(..., description=f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})")
    total_calories: ApiDecimal = Field(..., description="該餐總熱量 (kcal)")
    logs: list[DietLogRead] = Field(..., description="該餐所有飲食紀錄")

    @computed_field
    def meal_type_label(self) -> str:
        return self.meal_type.label


class MacroRatio(AutoSchema):
    """當日三大營養素熱量比例（圓餅圖用）"""

    protein_calories: ApiDecimal = Field(..., description="蛋白質熱量 (kcal)，g × 4")
    fat_calories: ApiDecimal = Field(..., description="脂肪熱量 (kcal)，g × 9")
    carbs_calories: ApiDecimal = Field(..., description="碳水熱量 (kcal)，g × 4")
    protein_ratio: float = Field(..., description="蛋白質佔總熱量 %")
    fat_ratio: float = Field(..., description="脂肪佔總熱量 %")
    carbs_ratio: float = Field(..., description="碳水佔總熱量 %")


class DailyDietDashboard(AutoSchema):
    """[儀表板] 單日飲食整合數據"""

    target_date: date = Field(..., description="查詢日期")
    meal_groups: list[MealGroupSummary] = Field(..., description="各餐別分組（含餐別熱量小計與所有紀錄）")
    macro_ratio: MacroRatio = Field(..., description="三大營養素熱量比例（圓餅圖）")
    nutrition_target_comparison: NutritionTargetComparison | None = Field(
        None, description="營養目標對比數據，無 target_calories 與 tdee 則為 null"
    )
