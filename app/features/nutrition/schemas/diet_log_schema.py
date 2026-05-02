from datetime import date, datetime
from uuid import uuid4

from pydantic import Field, computed_field

from app.shared.base_schema import AutoSchema
from app.shared.constants import MealType


class DietLogCreate(AutoSchema):
    """[新增請求] 建立飲食紀錄"""

    food_item_id: int = Field(..., description="食物資料庫 ID", examples=[10])
    serving_count: float = Field(..., gt=0, description="攝取份數 (必須大於 0)", examples=[1.0])
    meal_type: MealType = Field(
        ...,
        description=f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})",
        examples=[MealType.LUNCH],
    )
    record_at: datetime | None = Field(None, description="用餐時間 (未填則預設為當前時間)")
    client_uuid: str = Field(default_factory=lambda: str(uuid4()), description="客戶端唯一識別碼（Android 離線同步用）")


class DietLogBatchCreate(AutoSchema):
    """[建立請求] 批量新增"""

    items: list[DietLogCreate] = Field(..., description="要批量新增的飲食紀錄列表")


class DietLogSearchParams(AutoSchema):
    """[搜尋參數封裝] 飲食紀錄搜尋"""

    start_date: date | None = Field(default=None, title="起始日期", description="格式: YYYY-MM-DD")
    end_date: date | None = Field(default=None, title="結束日期", description="格式: YYYY-MM-DD")
    meal_type: MealType | None = Field(default=None, title="餐別篩選")
    page: int = Field(default=1, ge=1, title="頁碼")
    per_page: int = Field(default=20, ge=1, le=100, title="每頁筆數")


class DietLogSummaryParams(AutoSchema):
    """[統計參數封裝] 取得飲食統計數據"""

    start_date: date = Field(..., title="起始日期", description="統計開始日 (YYYY-MM-DD)")
    end_date: date = Field(..., title="結束日期", description="統計結束日 (YYYY-MM-DD)")
    page: int = Field(default=1, ge=1, title="頁碼")
    per_page: int = Field(default=20, ge=1, le=100, title="每頁筆數")


class DietLogDashboardParams(AutoSchema):
    """[查詢參數封裝] 取得單日飲食儀表板"""

    target_date: date = Field(
        ..., title="查詢日期", description="欲查詢的目標日期 (YYYY-MM-DD)", examples=["2026-04-01"]
    )


class DietLogRead(AutoSchema):
    """[回傳格式] 單筆飲食紀錄詳情 (含快照數據)"""

    id: int = Field(..., description="紀錄 ID")
    food_item_id: int | None = Field(None, description="原始食物 ID (若原始食物被刪除則為 null)")
    record_at: datetime = Field(..., description="紀錄時間點")
    meal_type: MealType = Field(..., description=f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})")
    serving_count: float = Field(..., description="攝取份數")
    snapshot_food_name: str = Field(..., description="食物名稱 (快照)")
    snapshot_brand: str | None = Field(None, description="品牌 (快照)")
    snapshot_unit: str | None = Field(None, description="單位 (快照)")
    logged_calories: float = Field(..., description="總熱量 (kcal)")
    logged_protein: float = Field(..., description="總蛋白質 (g)")
    logged_fat: float = Field(..., description="總脂肪 (g)")
    logged_carbs: float = Field(..., description="總碳水 (g)")
    logged_sodium: float = Field(..., description="總鈉 (mg)")

    @computed_field
    def meal_type_label(self) -> str:
        """中文餐別名稱，供前端直接顯示"""
        return self.meal_type.label

    @computed_field
    def display_title(self) -> str:
        brand_str = f"{self.snapshot_brand} " if self.snapshot_brand else ""
        return f"{brand_str}{self.snapshot_food_name} (x{self.serving_count})"


class DailySummary(AutoSchema):
    """[統計格式] 區間營養攝取總結"""

    target_date: date = Field(..., description="紀錄日期")
    total_calories: float = Field(..., description="總熱量 (kcal)")
    total_protein: float = Field(..., description="總蛋白質 (g)")
    total_fat: float = Field(..., description="總脂肪 (g)")
    total_carbohydrates: float = Field(..., description="總碳水 (g)")
    total_sodium: float = Field(..., description="總鈉 (mg)")
    record_count: int = Field(..., description="紀錄筆數")


class DietLogUpdate(AutoSchema):
    """[更新請求] 修改飲食紀錄"""

    serving_count: float | None = Field(None, gt=0, description="新的攝取份數")
    meal_type: MealType | None = Field(None, description="新的餐別")
    record_at: datetime | None = Field(None, description="新的用餐時間")


class MacroDetail(AutoSchema):
    """單一營養素的詳細狀態"""

    target: float = Field(..., description="目標值 (g 或 kcal)", examples=[2000.0])
    consumed: float = Field(..., description="已攝取 (g 或 kcal)", examples=[1500.0])
    remaining: float = Field(..., description="剩餘額度 (若小於0代表超標)", examples=[500.0])
    is_excess: bool = Field(..., description="是否超標", examples=[False])


class TdeeComparison(AutoSchema):
    """TDEE 與實際攝取對比（有 TDEE 才有值）"""

    has_tdee: bool = Field(..., description="是否有 TDEE 數據可供計算目標")
    calories: MacroDetail = Field(..., description="總熱量狀態")
    protein: MacroDetail = Field(..., description="蛋白質狀態")
    fat: MacroDetail = Field(..., description="脂肪狀態")
    carbs: MacroDetail = Field(..., description="碳水化合物狀態")


class MealGroupSummary(AutoSchema):
    """各餐別飲食紀錄與熱量小計"""

    meal_type: MealType = Field(..., description=f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})")
    total_calories: float = Field(..., description="該餐總熱量 (kcal)")
    logs: list[DietLogRead] = Field(..., description="該餐所有飲食紀錄")

    @computed_field
    def meal_type_label(self) -> str:
        return self.meal_type.label


class MacroRatio(AutoSchema):
    """當日三大營養素熱量比例（圓餅圖用）"""

    protein_calories: float = Field(..., description="蛋白質熱量 (kcal)，g × 4")
    fat_calories: float = Field(..., description="脂肪熱量 (kcal)，g × 9")
    carbs_calories: float = Field(..., description="碳水熱量 (kcal)，g × 4")
    protein_ratio: float = Field(..., description="蛋白質佔總熱量 %")
    fat_ratio: float = Field(..., description="脂肪佔總熱量 %")
    carbs_ratio: float = Field(..., description="碳水佔總熱量 %")


class DailyDietDashboard(AutoSchema):
    """[儀表板] 單日飲食整合數據"""

    target_date: date = Field(..., description="查詢日期")
    meal_groups: list[MealGroupSummary] = Field(..., description="各餐別分組（含餐別熱量小計與所有紀錄）")
    macro_ratio: MacroRatio = Field(..., description="三大營養素熱量比例（圓餅圖）")
    tdee_comparison: TdeeComparison | None = Field(None, description="TDEE 對比數據，無 TDEE 則為 null")
