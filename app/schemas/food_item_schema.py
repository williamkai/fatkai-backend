
from pydantic import BaseModel, Field, computed_field, ConfigDict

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

    # 份量資訊
    serving_amount: float
    serving_unit: str
    total_servings: float

    # 營養資訊 (基礎)
    calories: float
    protein: float
    fat: float
    carbohydrates: float

    # 🔥 [補齊] 營養資訊 (詳細) - 這裡一定要補上，否則前端拿不到數據
    saturated_fat: float | None = None
    trans_fat: float | None = None
    sugar: float | None = None
    fiber: float | None = None
    sodium: float | None = None

    # 權限與來源
    is_public: bool
    user_id: int | None
    original_food_id: int | None

    # 圖片 (預留)
    # images: list[FileResourceRead] = []

    @computed_field
    def display_title(self) -> str:
        """前端顯示用的標題 (ex: 統一 牛肉麵)"""
        brand_str = f"{self.brand} " if self.brand else ""
        return f"{brand_str}{self.name}"


# --- [Create] 建立用的 Schema ---
class FoodCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    brand: str | None = Field(None, max_length=50)
    description: str | None = None

    serving_amount: float = Field(1.0, gt=0)
    serving_unit: str = Field("g", max_length=20)
    total_servings: float = Field(1.0, gt=0)

    calories: float = Field(..., ge=0)
    protein: float = Field(..., ge=0)
    fat: float = Field(..., ge=0)
    carbohydrates: float = Field(..., ge=0)

    # 選填營養素
    sodium: float | None = None
    sugar: float | None = None
    fiber: float | None = None
    saturated_fat: float | None = None
    trans_fat: float | None = None


# --- [Update] 更新用的 Schema (全選填) ---
class FoodUpdate(BaseModel):
    name: str | None = Field(None, max_length=100)
    brand: str | None = Field(None, max_length=50)
    description: str | None = None

    serving_amount: float | None = Field(None, gt=0)
    serving_unit: str | None = Field(None, max_length=20)
    total_servings: float | None = Field(None, gt=0)

    calories: float | None = Field(None, ge=0)
    protein: float | None = Field(None, ge=0)
    fat: float | None = Field(None, ge=0)
    carbohydrates: float | None = Field(None, ge=0)

    # 🔥 [補齊] Update 也要確認有這些
    sodium: float | None = Field(None, ge=0)
    sugar: float | None = Field(None, ge=0)
    fiber: float | None = Field(None, ge=0)
    saturated_fat: float | None = Field(None, ge=0)
    trans_fat: float | None = Field(None, ge=0)