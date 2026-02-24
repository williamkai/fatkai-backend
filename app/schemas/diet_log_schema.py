# app/schemas/diet_log_schema.py
from datetime import date, datetime

from pydantic import Field, computed_field

from app.schemas.base import AutoSchema

# 定義餐別對照表 (方便維護與前端顯示)
MEAL_TYPE_MAP = {
    1: "早餐",
    2: "午餐",
    3: "晚餐",
    4: "點心"
}

# ==========================================
#  [Request] 寫入/更新請求 (Input)
# ==========================================
class DietLogCreate(AutoSchema):
    """
    [新增請求] 建立飲食紀錄
    """
    food_item_id: int = Field(..., description="食物資料庫 ID", examples=[10])
    serving_count: float = Field(..., gt=0, description="攝取份數 (必須大於 0)", examples=[1.0])
    meal_type: int = Field(..., ge=1, le=4, description="餐別 (1:早餐, 2:午餐, 3:晚餐, 4:點心)", examples=[2])
    record_at: datetime | None = Field(None, description="用餐時間 (未填則預設為當前時間)")

class DietLogBatchCreate(AutoSchema):
    """
    [建立請求] 批量新增 (例如：一次勾選多個食物加入早餐)
    """
    items: list[DietLogCreate] = Field(..., description="要批量新增的飲食紀錄列表")


# ==========================================
#  [Request] 搜尋參數 (Query Params)
# ==========================================
class DietLogSearchParams(AutoSchema):
    """
    [搜尋參數封裝] 飲食紀錄搜尋
    """
    start_date: date | None = Field(
        default=None,
        title="起始日期",  # 🔥 強制指定標題，取代自動生成的 "Start Date"
        description="格式: YYYY-MM-DD"
    )
    end_date: date | None = Field(
        default=None,
        title="結束日期",
        description="格式: YYYY-MM-DD"
    )
    meal_type: int | None = Field(
        default=None,
        title="餐別篩選",
        ge=1,
        le=4,
        description="1:早餐, 2:午餐, 3:晚餐, 4:點心"
    )
    page: int = Field(
        default=1,
        ge=1,
        title="頁碼",
        description="目前頁數"
    )
    per_page: int = Field(
        default=20,
        ge=1,
        le=100,
        title="每頁筆數",
        description="單頁顯示數量"
    )

class DietLogSummaryParams(AutoSchema):
    """
    [統計參數封裝] 取得飲食統計數據
    🔥 這裡不設 default=None，因為統計一定要有範圍，這樣 Swagger 就不會顯示 (null)
    """
    start_date: date = Field(
        ...,
        title="起始日期",
        description="統計開始日 (YYYY-MM-DD)"
    )
    end_date: date = Field(
        ...,
        title="結束日期",
        description="統計結束日 (YYYY-MM-DD)"
    )


# ==========================================
#  [Response] 讀取回傳 (Output)
# ==========================================
class DietLogRead(AutoSchema):
    """
    [回傳格式] 單筆飲食紀錄詳情 (含快照數據)
    """
    id: int = Field(..., description="紀錄 ID")
    food_item_id: int | None = Field(None, description="原始食物 ID (若原始食物被刪除則為 null)")

    # 紀錄情境
    record_at: datetime = Field(..., description="紀錄時間點")
    meal_type: int = Field(..., description="餐別代碼 (1:早餐, 2:午餐, 3:晚餐, 4:點心)")
    serving_count: float = Field(..., description="攝取份數 (例如 1.5 份)")

    # 快照資訊 (Snapshot) - 記錄當下的食物資訊，不受原始食物修改影響
    snapshot_food_name: str = Field(..., description="食物名稱 (快照)")
    snapshot_brand: str | None = Field(None, description="品牌 (快照)")
    snapshot_unit: str | None = Field(None, description="單位 (快照)")

    # 計算後的總營養素 (Calculated)
    logged_calories: float = Field(..., description="總熱量 (kcal)")
    logged_protein: float = Field(..., description="總蛋白質 (g)")
    logged_fat: float = Field(..., description="總脂肪 (g)")
    logged_carbs: float = Field(..., description="總碳水 (g)")
    logged_sodium: float = Field(..., description="總鈉 (mg)")

    # 🔥 [Computed] 自動轉換餐別名稱，前端直接顯示
    @computed_field
    def meal_type_name(self) -> str:
        return MEAL_TYPE_MAP.get(self.meal_type, "未知")

    # 🔥 [Computed] 前端顯示用的標題
    @computed_field
    def display_title(self) -> str:
        brand_str = f"{self.snapshot_brand} " if self.snapshot_brand else ""
        return f"{brand_str}{self.snapshot_food_name} (x{self.serving_count})"


class DailySummary(AutoSchema):
    """
    [統計格式] 當日營養攝取總結 (用於 Dashboard 圖表)
    """
    start_date: date = Field(..., description="起始日期")
    end_date: date = Field(..., description="結束日期")
    total_calories: float = Field(..., description="當日總熱量 (kcal)", examples=[2000.0])
    total_protein: float = Field(..., description="當日總蛋白質 (g)", examples=[150.0])
    total_fat: float = Field(..., description="當日總脂肪 (g)", examples=[60.0])
    total_carbohydrates: float = Field(..., description="當日總碳水 (g)", examples=[250.0])
    total_sodium: float = Field(..., description="當日總鈉 (mg)", examples=[2300.0])
    record_count: int = Field(..., description="當日紀錄筆數", examples=[5])


# ==========================================
#  [Update] 更新用的 Schema (Input)
# ==========================================
class DietLogUpdate(AutoSchema):
    """
    [更新請求] 修改飲食紀錄 (僅能修改份量、時間與餐別)
    注意：修改份量會觸發後端重新計算營養素快照
    """
    serving_count: float | None = Field(None, gt=0, description="新的攝取份數")
    meal_type: int | None = Field(None, ge=1, le=4, description="新的餐別")
    record_at: datetime | None = Field(None, description="新的用餐時間")
