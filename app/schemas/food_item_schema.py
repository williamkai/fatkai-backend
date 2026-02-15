from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, ConfigDict, computed_field

from app.schemas.base import AutoSchema


# --- 共用組件 (Composition) ---
class ServingInfo(BaseModel):
    amount: float = Field(..., description="每份數值")
    unit: str = Field(..., description="單位 (g, ml, 份)")
    total_servings: float = Field(..., description="本包裝含幾份")


class NutritionInfo(BaseModel):
    calories: float = Field(..., description="熱量 (kcal)")
    protein: float = Field(..., description="蛋白質 (g)")
    fat: float = Field(..., description="脂肪總量 (g)")
    carbohydrates: float = Field(..., description="碳水總量 (g)")
    # 選填細項
    saturated_fat: float | None = None
    trans_fat: float | None = None
    sugar: float | None = None
    fiber: float | None = None
    sodium: float | None = None


# --- [Read] 讀取用的 Schema ---
class FoodRead(AutoSchema):
    id: int
    name: str
    brand: str | None = None
    description: str | None = None

    # 這裡我們把扁平的 Model 轉回巢狀結構 (方便前端顯示)
    # Pydantic v2 可以用 @computed_field 或是 root_validator 做，
    # 但最簡單是直接定義欄位，由 Repository 層或 ORM 轉換。
    # 這裡我們為了效能，保持扁平讀取，前端如有需要再組裝，或者用下列 computed_field:

    serving_amount: float
    serving_unit: str
    total_servings: float

    calories: float
    protein: float
    fat: float
    carbohydrates: float
    # ... 其他細項可視需求加入 ...

    is_public: bool
    user_id: int | None
    original_food_id: int | None

    # 圖片支援
    # images: list[FileResourceRead] = [] # 等之後 FileSchema 寫好再打開

    @computed_field
    def display_title(self) -> str:
        brand_str = f"{self.brand} " if self.brand else ""
        return f"{brand_str}{self.name}"


# --- [Create] 建立用的 Schema ---
class FoodCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    brand: str | None = Field(None, max_length=50)
    description: str | None = None

    # 份量
    serving_amount: float = Field(1.0, gt=0)
    serving_unit: str = Field("g", max_length=20)
    total_servings: float = Field(1.0, gt=0)

    # 營養 (必填)
    calories: float = Field(..., ge=0)
    protein: float = Field(..., ge=0)
    fat: float = Field(..., ge=0)
    carbohydrates: float = Field(..., ge=0)

    # 營養 (選填)
    sodium: float | None = None
    sugar: float | None = None
    fiber: float | None = None
    saturated_fat: float | None = None
    trans_fat: float | None = None


# --- [Update] 更新用的 Schema (全選填) ---
class FoodUpdate(BaseModel):
    name: str | None = None
    brand: str | None = None
    description: str | None = None

    serving_amount: float | None = None
    serving_unit: str | None = None
    total_servings: float | None = None

    calories: float | None = None
    protein: float | None = None
    fat: float | None = None
    carbohydrates: float | None = None
    sodium: float | None = None
    # ... 其他略 ...