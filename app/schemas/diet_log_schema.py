# app/schemas/diet_log_schema.py
from datetime import date, datetime

from pydantic import Field, computed_field

from app.core.constants import MealType
from app.schemas.base import AutoSchema


class DietLogCreate(AutoSchema):
    """[新增請求] 建立飲食紀錄"""

    food_item_id: int = Field(..., description="食物資料庫 ID", examples=[10])
    serving_count: float = Field(..., gt=0, description="攝取份數 (必須大於 0)", examples=[1.0])

    # MealType 是 str Enum，Pydantic 自動驗證傳入值是否為合法值
    # 傳入 "lunch" → 驗證通過；傳入 "invalid" → 自動 422
    # 不需要 ge/le，不需要 @field_validator
    meal_type: MealType = Field(
        ...,
        description=f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})",
        examples=[MealType.LUNCH],
    )
    record_at: datetime | None = Field(None, description="用餐時間 (未填則預設為當前時間)")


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


class DietLogRead(AutoSchema):
    """[回傳格式] 單筆飲食紀錄詳情 (含快照數據)"""

    id: int = Field(..., description="紀錄 ID")
    food_item_id: int | None = Field(None, description="原始食物 ID (若原始食物被刪除則為 null)")

    record_at: datetime = Field(..., description="紀錄時間點")

    # DB 存的是字串 "lunch"，回傳也是字串，前端直接顯示或自行對應中文
    meal_type: str = Field(..., description="餐別 (breakfast/lunch/dinner/snack)")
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
        try:
            return MealType(self.meal_type).label
        except ValueError:
            return "未知"

    @computed_field
    def display_title(self) -> str:
        brand_str = f"{self.snapshot_brand} " if self.snapshot_brand else ""
        return f"{brand_str}{self.snapshot_food_name} (x{self.serving_count})"


class DailySummary(AutoSchema):
    """[統計格式] 區間營養攝取總結"""

    start_date: date = Field(..., description="起始日期")
    end_date: date = Field(..., description="結束日期")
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
