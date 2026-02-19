# app/schemas/diet_log_schema.py
from datetime import date, datetime

from pydantic import Field, computed_field

from app.models.diet_log import DietLog  # 僅用於 type hinting 或屬性參考
from app.schemas.base import AutoSchema


# ==========================================
#  共用組件 (Composition)
# ==========================================
class DietNutrients(AutoSchema):
    """[Inner] 營養素攝取細節"""
    calories: float = Field(..., description="攝取總熱量 (kcal)")
    protein: float = Field(..., description="攝取總蛋白質 (g)")
    fat: float = Field(..., description="攝取總脂肪 (g)")
    carbohydrates: float = Field(..., description="攝取總碳水 (g)")
    sodium: float = Field(..., description="攝取總鈉 (mg)")


class DietRecordInfo(AutoSchema):
    """[Inner] 紀錄快照詳情"""
    snapshot_food_name: str = Field(..., description="食物名稱 (快照)")
    snapshot_brand: str | None = Field(None, description="品牌 (快照)")
    snapshot_unit: str | None = Field(None, description="單位 (快照)")

    # 這裡我們可以用 flatten 的方式，或者維持巢狀，視你的前端需求
    # 根據你的 Model，數值是存在 DietLog 表上的，所以這裡可以讓 Pydantic 自動從 Model 提取

    @computed_field
    def nutrients(self) -> DietNutrients:
        # 注意：因為是從 DietLog ORM 讀取，self 在這裡是 Pydantic model
        # 但如果是 from_attributes，我們會希望直接從 ORM 取值
        # 簡單作法：在 Read Schema 層級處理
        return DietNutrients(
            calories=self.logged_calories,  # type: ignore
            protein=self.logged_protein,  # type: ignore
            fat=self.logged_fat,  # type: ignore
            carbohydrates=self.logged_carbs,  # type: ignore
            sodium=self.logged_sodium  # type: ignore
        )


# ==========================================
#  [Read] 讀取用的 Schema (Output)
# ==========================================
class DietLogRead(AutoSchema):
    """對應 Flask 的 DietLogItemData"""
    id: int
    record_at: datetime
    meal_type: int
    serving_count: float

    # 直接映射 Model 的欄位
    logged_calories: float
    logged_protein: float
    logged_fat: float
    logged_carbs: float
    logged_sodium: float

    # 快照資訊
    snapshot_food_name: str
    snapshot_brand: str | None
    snapshot_unit: str | None

    @computed_field
    def meal_type_name(self) -> str:
        # 這裡可以之後補上 Enum 轉換邏輯，暫時回傳字串
        return str(self.meal_type)


class DailySummary(AutoSchema):
    """[Inner] 當日營養統計數據"""
    date: date
    total_calories: float
    total_protein: float
    total_fat: float
    total_carbohydrates: float
    total_sodium: float


# ==========================================
#  [Create] 寫入用的 Schema (Input)
# ==========================================
class DietLogCreate(AutoSchema):
    """對應 Flask 的 DietLogCreateInput"""
    food_item_id: int = Field(..., description="食物資料庫 ID")
    serving_count: float = Field(..., gt=0, description="攝取份數")
    meal_type: int = Field(..., ge=1, le=4, description="餐別: 1=早, 2=午, 3=晚, 4=點心")
    record_at: datetime | None = Field(None, description="用餐時間 (未填則默認當前)")


class DietLogUpdate(AutoSchema):
    """對應 Flask 的 DietLogUpdateInput (全選填)"""
    serving_count: float | None = Field(None, gt=0)
    meal_type: int | None = Field(None, ge=1, le=4)
    record_at: datetime | None = Field(None)


# ==========================================
#  Search Query (Query Parameters)
# ==========================================
class DietLogSearchQuery(AutoSchema):
    start_date: date
    end_date: date